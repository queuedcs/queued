using System.Net.Http.Headers;
using System.Text;
using System.Text.Json;
using System.Text.Json.Serialization;
using CounterStrikeSharp.API;
using CounterStrikeSharp.API.Core;
using CounterStrikeSharp.API.Core.Attributes;
using CounterStrikeSharp.API.Modules.Commands;
using CounterStrikeSharp.API.Modules.Events;
using CounterStrikeSharp.API.Modules.Timers;
using CounterStrikeSharp.API.Modules.Utils;
using Microsoft.Extensions.Logging;

namespace QueuedReporter;

public class QueuedConfig : BasePluginConfig
{
    [JsonPropertyName("ApiBase")]
    public string ApiBase { get; set; } = "https://www.queuedcs.com";

    // Public address of this server, the same value passed to owner/add_server.py --addr.
    // Used to find the active Queued match automatically.
    [JsonPropertyName("ServerAddr")]
    public string ServerAddr { get; set; } = "";

    // Optional fixed match id. Leave empty for automatic lookup by ServerAddr.
    [JsonPropertyName("MatchId")]
    public string MatchId { get; set; } = "";

    // Must match SERVER_API_KEY in owner/queued.env.
    [JsonPropertyName("ServerApiKey")]
    public string ServerApiKey { get; set; } = "";
}

[MinimumApiVersion(80)]
public class QueuedReporterPlugin : BasePlugin, IPluginConfig<QueuedConfig>
{
    public override string ModuleName => "QueuedReporter";
    public override string ModuleVersion => "1.0.0";
    public override string ModuleAuthor => "Queued";
    public override string ModuleDescription => "Reports Queued match results and player stats to the web app.";

    public QueuedConfig Config { get; set; } = new();

    private static readonly HttpClient Http = new() { Timeout = TimeSpan.FromSeconds(15) };
    private readonly object _lock = new();

    private sealed class PlayerTrack
    {
        public string Name = "";
        public int Kills;
        public int Deaths;
        public int Assists;
        public int HeadshotKills;
        public int Damage;
        public int LastSide;
        public Dictionary<int, int> KillsByRound = new();
        public HashSet<int> AssistRounds = new();
        public HashSet<int> DeathRounds = new();
        public HashSet<int> TradedRounds = new();
        public HashSet<int> PresentRounds = new();
    }

    private sealed class StatSnapshot
    {
        public int Kills;
        public int Deaths;
        public int Assists;
        public int HeadshotKills;
        public int Damage;
    }

    private sealed class DeathRecord
    {
        public string Victim = "";
        public string Killer = "";
        public int Round;
        public double Time;
    }

    private sealed class RoundOutcome
    {
        public int WinnerSide;
        public List<string> SteamIds = new();
    }

    private readonly Dictionary<string, PlayerTrack> _players = new();
    private readonly Dictionary<string, string> _teamBySteam = new();
    private readonly HashSet<string> _roster = new();
    private readonly Dictionary<string, StatSnapshot> _lastStats = new();
    private readonly List<DeathRecord> _deaths = new();
    private readonly List<RoundOutcome> _outcomes = new();

    private int _round;
    private int _reported;
    private int _generation;
    private bool _live;
    private string _matchId = "";
    private string _assignedMatchId = "";
    private string _targetMap = "";
    private string _tStartTeam = "";
    private string _warmupEndedFor = "";

    private static readonly Dictionary<string, string> MapFiles = new(StringComparer.OrdinalIgnoreCase)
    {
        ["Mirage"] = "de_mirage",
        ["Inferno"] = "de_inferno",
        ["Nuke"] = "de_nuke",
        ["Ancient"] = "de_ancient",
        ["Anubis"] = "de_anubis",
        ["Dust II"] = "de_dust2",
        ["Train"] = "de_train",
        ["Overpass"] = "de_overpass",
        ["Cache"] = "de_cache",
        ["Cobblestone"] = "de_cbble",
    };

    public void OnConfigParsed(QueuedConfig config)
    {
        config.ApiBase = (config.ApiBase ?? "").Trim().TrimEnd('/');
        if (config.ApiBase.Length == 0) config.ApiBase = "https://www.queuedcs.com";
        config.ServerAddr = (config.ServerAddr ?? "").Trim();
        config.MatchId = (config.MatchId ?? "").Trim();
        config.ServerApiKey = (config.ServerApiKey ?? "").Trim();
        Config = config;
    }

    public override void Load(bool hotReload)
    {
        RegisterEventHandler<EventBeginNewMatch>(OnBeginNewMatch);
        RegisterEventHandler<EventRoundStart>(OnRoundStart);
        RegisterEventHandler<EventRoundEnd>(OnRoundEnd);
        RegisterEventHandler<EventPlayerDeath>(OnPlayerDeath);
        RegisterEventHandler<EventPlayerHurt>(OnPlayerHurt);
        RegisterEventHandler<EventPlayerTeam>(OnPlayerTeam);
        RegisterEventHandler<EventPlayerDisconnect>(OnPlayerDisconnect);
        RegisterEventHandler<EventGameEnd>(OnGameEnd);
        RegisterEventHandler<EventCsWinPanelMatch>(OnWinPanelMatch);

        AddCommand("css_queued_match", "Set the Queued match id for this server (server console only).", (player, info) =>
        {
            if (player != null)
            {
                info.ReplyToCommand("Only the server console can set the Queued match id.");
                return;
            }
            var id = info.GetArg(1).Trim();
            if (id.Length == 0 || id.Length > 64 || !id.All(c => char.IsLetterOrDigit(c) || c == '_' || c == '-'))
            {
                info.ReplyToCommand("Usage: css_queued_match <matchId>");
                return;
            }
            int gen;
            lock (_lock)
            {
                ResetTrackingLocked();
                _assignedMatchId = id;
                _matchId = id;
                _live = true;
                gen = _generation;
            }
            SaveAssignment(id);
            info.ReplyToCommand("Queued match set to " + id);
            _ = FetchRosterAsync(gen);
        });

        LoadAssignment();
        // After a server restart mid-match, pick the roster and map back up so
        // the warmup check and stat tracking can continue.
        if (_assignedMatchId.Length > 0) _ = FetchRosterAsync(_generation);
        AddTimer(2.0f, CheckWarmupReady, TimerFlags.REPEAT);
        if (Config.ServerApiKey.Length == 0)
            Logger.LogWarning("QueuedReporter: ServerApiKey is empty. Set it in the plugin config.");
    }

    private string ApiBase => (Config.ApiBase ?? "https://www.queuedcs.com").Trim().TrimEnd('/');
    private string ServerKey => (Config.ServerApiKey ?? "").Trim();

    private static string? Sid(CCSPlayerController? p)
    {
        if (p is null) return null;
        try
        {
            if (!p.IsValid) return null;
            return p.AuthorizedSteamID?.SteamId64.ToString();
        }
        catch
        {
            return null;
        }
    }

    private static string SideLabel(int side) => side == 2 ? "T" : side == 3 ? "CT" : "";

    private void ResetTrackingLocked()
    {
        _players.Clear();
        _teamBySteam.Clear();
        _roster.Clear();
        _lastStats.Clear();
        _deaths.Clear();
        _outcomes.Clear();
        _round = 0;
        _reported = 0;
        _live = false;
        _matchId = "";
        _targetMap = "";
        _tStartTeam = "";
        _warmupEndedFor = "";
        _generation++;
    }

    private static int? DesiredSide(string rosterTeam, string tStartTeam)
    {
        if (tStartTeam != "T1" && tStartTeam != "T2") return null;
        string team = (rosterTeam ?? "").Trim().ToUpperInvariant();
        if (team != "T1" && team != "T2") return null;
        // CS2 team numbers: 2 = T, 3 = CT. The final-map picker starts on T.
        return team == tStartTeam ? 2 : 3;
    }

    private static string Cs2MapFile(string? map)
    {
        string name = (map ?? "").Trim();
        if (MapFiles.TryGetValue(name, out var file)) return file;
        if (name.StartsWith("de_", StringComparison.OrdinalIgnoreCase) || name.StartsWith("cs_", StringComparison.OrdinalIgnoreCase))
            return name.ToLowerInvariant();
        return "";
    }

    private PlayerTrack EnsurePlayerLocked(string sid, CCSPlayerController? p, int side = 0)
    {
        if (!_players.TryGetValue(sid, out var t))
        {
            t = new PlayerTrack();
            _players[sid] = t;
        }
        if (p != null)
        {
            try { t.Name = p.PlayerName ?? t.Name; } catch { }
            if (side == 0) { try { side = p.TeamNum; } catch { } }
        }
        if (side == 2 || side == 3) t.LastSide = side;
        return t;
    }

    private StatSnapshot? SnapshotLive(CCSPlayerController? p)
    {
        if (p is null) return null;
        try
        {
            if (!p.IsValid) return null;
            var ms = p.ActionTrackingServices?.MatchStats;
            if (ms is null) return null;
            return new StatSnapshot
            {
                Kills = ms.Kills,
                Deaths = ms.Deaths,
                Assists = ms.Assists,
                HeadshotKills = ms.HeadShotKills,
                Damage = ms.Damage,
            };
        }
        catch
        {
            return null;
        }
    }

    private HookResult OnBeginNewMatch(EventBeginNewMatch @event, GameEventInfo info)
    {
        int gen;
        string assigned;
        lock (_lock)
        {
            ResetTrackingLocked();
            assigned = _assignedMatchId;
            _matchId = assigned.Length > 0 ? assigned : (Config.MatchId ?? "").Trim();
            _live = true;
            gen = _generation;
        }
        if (assigned.Length > 0)
            Logger.LogInformation("QueuedReporter: new match started for assigned match {MatchId}.", assigned);
        else
            Logger.LogInformation("QueuedReporter: new match started; looking up match info by server address.");
        _ = FetchRosterAsync(gen);
        return HookResult.Continue;
    }

    private HookResult OnRoundStart(EventRoundStart @event, GameEventInfo info)
    {
        int round;
        lock (_lock)
        {
            if (!_live) return HookResult.Continue;
            _round++;
            round = _round;
        }
        foreach (var p in Utilities.GetPlayers())
        {
            var sid = Sid(p);
            if (sid is null) continue;
            int side;
            try { side = p.TeamNum; } catch { continue; }
            if (side != 2 && side != 3) continue;
            lock (_lock)
            {
                if (!_live || round != _round) continue;
                var t = EnsurePlayerLocked(sid, p, side);
                t.PresentRounds.Add(round);
            }
        }
        return HookResult.Continue;
    }

    private HookResult OnRoundEnd(EventRoundEnd @event, GameEventInfo info)
    {
        int winner = @event.Winner;
        if (winner != 2 && winner != 3) return HookResult.Continue;
        var winners = new List<string>();
        foreach (var p in Utilities.GetPlayers())
        {
            int side;
            try { side = p.TeamNum; } catch { continue; }
            if (side != winner) continue;
            var sid = Sid(p);
            if (sid != null) winners.Add(sid);
        }
        lock (_lock)
        {
            if (!_live) return HookResult.Continue;
            _outcomes.Add(new RoundOutcome { WinnerSide = winner, SteamIds = winners });
        }
        return HookResult.Continue;
    }

    private HookResult OnPlayerDeath(EventPlayerDeath @event, GameEventInfo info)
    {
        var attacker = @event.Attacker;
        var victim = @event.Userid;
        var a = Sid(attacker);
        var v = Sid(victim);
        if (a is null || v is null || a == v) return HookResult.Continue;
        try
        {
            if (attacker!.TeamNum == victim!.TeamNum) return HookResult.Continue;
        }
        catch
        {
            return HookResult.Continue;
        }
        var assist = Sid(@event.Assister);
        double nowTime = Server.CurrentTime;
        lock (_lock)
        {
            if (!_live) return HookResult.Continue;
            var ap = EnsurePlayerLocked(a, attacker);
            var vp = EnsurePlayerLocked(v, victim);
            ap.Kills++;
            if (@event.Headshot) ap.HeadshotKills++;
            ap.KillsByRound.TryGetValue(_round, out var rk);
            ap.KillsByRound[_round] = rk + 1;
            vp.Deaths++;
            vp.DeathRounds.Add(_round);
            if (assist is not null && assist != a && assist != v)
            {
                var sp = EnsurePlayerLocked(assist, @event.Assister);
                sp.Assists++;
                sp.AssistRounds.Add(_round);
            }
            // A death is traded when the killer dies within 5 seconds of the same round.
            foreach (var d in _deaths)
            {
                if (d.Round == _round && d.Killer == v && nowTime - d.Time <= 5.0
                    && _players.TryGetValue(d.Victim, out var prior))
                {
                    prior.TradedRounds.Add(d.Round);
                }
            }
            _deaths.Add(new DeathRecord { Victim = v, Killer = a, Round = _round, Time = nowTime });
        }
        return HookResult.Continue;
    }

    private HookResult OnPlayerHurt(EventPlayerHurt @event, GameEventInfo info)
    {
        var attacker = @event.Attacker;
        var victim = @event.Userid;
        var a = Sid(attacker);
        var v = Sid(victim);
        if (a is null || v is null || a == v) return HookResult.Continue;
        try
        {
            if (attacker!.TeamNum == victim!.TeamNum) return HookResult.Continue;
        }
        catch
        {
            return HookResult.Continue;
        }
        int dmg = Math.Max(0, @event.DmgHealth);
        lock (_lock)
        {
            if (!_live) return HookResult.Continue;
            var ap = EnsurePlayerLocked(a, attacker);
            ap.Damage += dmg;
        }
        return HookResult.Continue;
    }

    private HookResult OnPlayerTeam(EventPlayerTeam @event, GameEventInfo info)
    {
        var p = @event.Userid;
        var sid = Sid(p);
        if (sid is null) return HookResult.Continue;
        int side = @event.Team;
        if (side != 2 && side != 3) return HookResult.Continue;
        lock (_lock)
        {
            if (!_live) return HookResult.Continue;
            var t = EnsurePlayerLocked(sid, p, side);
            t.LastSide = side;
        }
        return HookResult.Continue;
    }

    private HookResult OnPlayerDisconnect(EventPlayerDisconnect @event, GameEventInfo info)
    {
        var p = @event.Userid;
        var sid = Sid(p);
        if (sid is null) return HookResult.Continue;
        var snap = SnapshotLive(p);
        lock (_lock)
        {
            if (!_live) return HookResult.Continue;
            EnsurePlayerLocked(sid, p);
            if (snap != null) _lastStats[sid] = snap;
        }
        return HookResult.Continue;
    }

    private HookResult OnGameEnd(EventGameEnd @event, GameEventInfo info)
    {
        FinishMatch();
        return HookResult.Continue;
    }

    private HookResult OnWinPanelMatch(EventCsWinPanelMatch @event, GameEventInfo info)
    {
        FinishMatch();
        return HookResult.Continue;
    }

    private string AssignmentFile => Path.Combine(ModuleDirectory ?? ".", "queued_match.txt");

    private void LoadAssignment()
    {
        try
        {
            if (!File.Exists(AssignmentFile)) return;
            string id = File.ReadAllText(AssignmentFile).Trim();
            if (id.Length == 0 || id.Length > 64 || !id.All(c => char.IsLetterOrDigit(c) || c == '_' || c == '-'))
                return;
            lock (_lock) { _assignedMatchId = id; _matchId = id; }
            Logger.LogInformation("QueuedReporter: loaded assigned match {MatchId} from disk.", id);
        }
        catch (Exception ex)
        {
            Logger.LogWarning("QueuedReporter: could not read the assigned match: {Message}", ex.Message);
        }
    }

    private void SaveAssignment(string id)
    {
        try
        {
            if (id.Length == 0)
            {
                if (File.Exists(AssignmentFile)) File.Delete(AssignmentFile);
                return;
            }
            File.WriteAllText(AssignmentFile, id);
        }
        catch (Exception ex)
        {
            Logger.LogWarning("QueuedReporter: could not save the assigned match: {Message}", ex.Message);
        }
    }

    private async Task FetchRosterAsync(int generation)
    {
        if (ServerKey.Length == 0) return;
        string mid, addr;
        lock (_lock)
        {
            mid = _matchId;
            addr = (Config.ServerAddr ?? "").Trim();
        }
        if (mid.Length == 0 && addr.Length == 0)
        {
            Logger.LogWarning("QueuedReporter: set ServerAddr or MatchId in the plugin config.");
            return;
        }
        string query = mid.Length > 0
            ? "matchId=" + Uri.EscapeDataString(mid)
            : "addr=" + Uri.EscapeDataString(addr);
        string url = ApiBase + "/api/server/match?" + query;
        try
        {
            using var req = new HttpRequestMessage(HttpMethod.Get, url);
            req.Headers.Authorization = new AuthenticationHeaderValue("Bearer", ServerKey);
            using var resp = await Http.SendAsync(req);
            string body = await resp.Content.ReadAsStringAsync();
            if (!resp.IsSuccessStatusCode)
            {
                Logger.LogWarning("QueuedReporter: match lookup returned {Status}: {Body}", (int)resp.StatusCode, body);
                return;
            }
            using var doc = JsonDocument.Parse(body);
            var match = doc.RootElement.GetProperty("match");
            string id = match.TryGetProperty("id", out var idEl) ? (idEl.GetString() ?? "") : "";
            if (id.Length == 0) return;
            string cs2Map = Cs2MapFile(match.TryGetProperty("map", out var mapEl) ? mapEl.GetString() : "");
            string tStartTeam = (match.TryGetProperty("tStartTeam", out var startEl) ? (startEl.GetString() ?? "") : "").Trim().ToUpperInvariant();
            if (tStartTeam != "T1" && tStartTeam != "T2") tStartTeam = "";

            var roster = new HashSet<string>();
            var teamBySteam = new Dictionary<string, string>();
            if (match.TryGetProperty("players", out var playersEl) && playersEl.ValueKind == JsonValueKind.Array)
            {
                foreach (var p in playersEl.EnumerateArray())
                {
                    string sid = p.TryGetProperty("steamid64", out var sv) ? (sv.GetString() ?? "") : "";
                    string team = p.TryGetProperty("team", out var tv) ? (tv.GetString() ?? "") : "";
                    if (sid.Length == 0) continue;
                    roster.Add(sid);
                    if (team.Length > 0) teamBySteam[sid] = team;
                }
            }

            lock (_lock)
            {
                if (generation != _generation) return;
                _matchId = id;
                _targetMap = cs2Map;
                _tStartTeam = tStartTeam;
                _roster.Clear();
                foreach (var sid in roster) _roster.Add(sid);
                _teamBySteam.Clear();
                foreach (var kv in teamBySteam) _teamBySteam[kv.Key] = kv.Value;
                foreach (var sid in roster) EnsurePlayerLocked(sid, null);
            }
            Logger.LogInformation("QueuedReporter: tracking match {MatchId} with {Count} players (map {Map}).", id, roster.Count, cs2Map.Length > 0 ? cs2Map : "unchanged");
            if (cs2Map.Length > 0)
            {
                Server.NextWorldUpdate(() =>
                {
                    lock (_lock)
                    {
                        if (generation != _generation || !string.Equals(_targetMap, cs2Map, StringComparison.OrdinalIgnoreCase)) return;
                    }
                    if (!string.Equals(Server.MapName, cs2Map, StringComparison.OrdinalIgnoreCase))
                    {
                        Logger.LogInformation("QueuedReporter: changing map to {Map} for match {MatchId}.", cs2Map, id);
                        Server.ExecuteCommand("changelevel " + cs2Map);
                    }
                });
            }
        }
        catch (Exception ex)
        {
            Logger.LogWarning("QueuedReporter: match lookup failed: {Message}", ex.Message);
        }
    }

    // Ends warmup once every player on the Queued roster is connected and the
    // server is on the match map. queued.cfg sets a long mp_warmuptime so the
    // match does not start early with fewer than 10 players.
    private void CheckWarmupReady()
    {
        string assigned;
        string targetMap;
        string startTeam;
        int gen;
        int rosterCount;
        HashSet<string> roster;
        Dictionary<string, string> teamBySteam;
        lock (_lock)
        {
            assigned = _assignedMatchId;
            if (assigned.Length == 0 || _warmupEndedFor == assigned) return;
            rosterCount = _roster.Count;
            if (rosterCount == 0) return;
            targetMap = _targetMap;
            startTeam = _tStartTeam;
            gen = _generation;
            roster = new HashSet<string>(_roster);
            teamBySteam = new Dictionary<string, string>(_teamBySteam);
        }
        if (targetMap.Length > 0 && !string.Equals(Server.MapName, targetMap, StringComparison.OrdinalIgnoreCase)) return;
        var rules = Utilities.GetGameRules();
        if (rules == null || !rules.WarmupPeriod) return;
        int connected = 0;
        bool sidesReady = true;
        int moved = 0;
        foreach (var p in Utilities.GetPlayers())
        {
            var sid = Sid(p);
            if (sid is null || !roster.Contains(sid)) continue;
            connected++;
            teamBySteam.TryGetValue(sid, out var rosterTeam);
            int? wanted = DesiredSide(rosterTeam ?? "", startTeam);
            if (wanted is not int side) continue;
            int current = 0;
            try { current = p.TeamNum; } catch { }
            if (current == side) continue;
            try
            {
                p.ChangeTeam(side == 2 ? CsTeam.Terrorist : CsTeam.CounterTerrorist);
                moved++;
            }
            catch { }
            sidesReady = false;
        }
        if (connected < rosterCount) return;
        if (!sidesReady)
        {
            if (moved > 0)
                Logger.LogInformation("QueuedReporter: moving {Moved} player(s) to their Queued sides before warmup ends (match {MatchId}).", moved, assigned);
            return;
        }
        lock (_lock)
        {
            if (gen != _generation || _assignedMatchId != assigned || _warmupEndedFor == assigned) return;
            _warmupEndedFor = assigned;
        }
        Logger.LogInformation("QueuedReporter: all {Count} players connected and on their sides for match {MatchId}; ending warmup.", rosterCount, assigned);
        Server.ExecuteCommand("mp_warmup_end");
    }

    private void FinishMatch()
    {
        if (Interlocked.Exchange(ref _reported, 1) == 1) return;
        string mid;
        string json;
        lock (_lock)
        {
            if (!_live)
            {
                return;
            }
            _live = false;
            mid = _matchId;
            var payload = BuildPayloadLocked(mid);
            if (payload is null) return;
            json = JsonSerializer.Serialize(payload);
            // The match is over; the next match must get a new assignment.
            _assignedMatchId = "";
        }
        SaveAssignment("");
        if (ServerKey.Length == 0)
        {
            Logger.LogWarning("QueuedReporter: ServerApiKey is empty; cannot report match {MatchId}.", mid);
            return;
        }
        string url = ApiBase + "/api/server/event";
        _ = Task.Run(async () =>
        {
            try
            {
                using var req = new HttpRequestMessage(HttpMethod.Post, url);
                req.Headers.Authorization = new AuthenticationHeaderValue("Bearer", ServerKey);
                req.Content = new StringContent(json, Encoding.UTF8, "application/json");
                using var resp = await Http.SendAsync(req);
                string body = await resp.Content.ReadAsStringAsync();
                if (resp.IsSuccessStatusCode)
                    Logger.LogInformation("QueuedReporter: match {MatchId} reported: {Body}", mid, body);
                else
                    Logger.LogWarning("QueuedReporter: match {MatchId} report failed {Status}: {Body}", mid, (int)resp.StatusCode, body);
            }
            catch (Exception ex)
            {
                Logger.LogWarning("QueuedReporter: match {MatchId} report error: {Message}", mid, ex.Message);
            }
        });
    }

    private Dictionary<string, object?>? BuildPayloadLocked(string mid)
    {
        if (mid.Length == 0)
        {
            Logger.LogWarning("QueuedReporter: no match id. Set ServerAddr or run css_queued_match <matchId>.");
            return null;
        }

        var live = new Dictionary<string, CCSPlayerController>();
        var liveStats = new Dictionary<string, StatSnapshot>();
        foreach (var p in Utilities.GetPlayers())
        {
            var sid = Sid(p);
            if (sid is null) continue;
            live[sid] = p;
            var snap = SnapshotLive(p);
            if (snap != null) liveStats[sid] = snap;
        }

        int rounds = Math.Max(_round, _outcomes.Count);
        try
        {
            var rules = Utilities.GetGameRules();
            if (rules != null) rounds = Math.Max(rounds, rules.TotalRoundsPlayed);
        }
        catch { }
        rounds = Math.Max(1, rounds);

        var steamIds = new SortedSet<string>(_roster);
        foreach (var sid in _players.Keys) steamIds.Add(sid);
        foreach (var sid in liveStats.Keys) steamIds.Add(sid);
        foreach (var sid in _lastStats.Keys) steamIds.Add(sid);

        var playerRows = new List<Dictionary<string, object?>>();
        foreach (var sid in steamIds)
        {
            _players.TryGetValue(sid, out var t);
            StatSnapshot? snap = null;
            if (liveStats.TryGetValue(sid, out var ls)) snap = ls;
            else if (_lastStats.TryGetValue(sid, out var saved)) snap = saved;
            int kills = snap?.Kills ?? t?.Kills ?? 0;
            int deaths = snap?.Deaths ?? t?.Deaths ?? 0;
            int assists = snap?.Assists ?? t?.Assists ?? 0;
            int headshots = snap?.HeadshotKills ?? t?.HeadshotKills ?? 0;
            int damage = snap?.Damage ?? t?.Damage ?? 0;

            string team = "";
            if (_teamBySteam.TryGetValue(sid, out var rosterTeam) && rosterTeam.Length > 0)
                team = rosterTeam;
            else if (t != null && (t.LastSide == 2 || t.LastSide == 3))
                team = SideLabel(t.LastSide);
            else if (live.TryGetValue(sid, out var lp))
            {
                try { team = SideLabel(lp.TeamNum); } catch { }
            }

            int kastRounds = 0;
            if (t != null)
            {
                for (int r = 1; r <= rounds; r++)
                {
                    bool hadKill = t.KillsByRound.TryGetValue(r, out var rk) && rk > 0;
                    bool hadAssist = t.AssistRounds.Contains(r);
                    bool died = t.DeathRounds.Contains(r);
                    bool present = t.PresentRounds.Contains(r);
                    bool traded = t.TradedRounds.Contains(r);
                    if (hadKill || hadAssist || traded || (present && !died)) kastRounds++;
                }
            }
            double kast = Math.Clamp(100.0 * kastRounds / rounds, 0, 100);
            double adr = Math.Round((double)damage / rounds, 1);
            double hsPct = kills > 0 ? Math.Clamp(100.0 * headshots / kills, 0, 100) : 0;
            hsPct = Math.Round(hsPct, 1);

            double kpr = kills / (double)rounds;
            double surv = Math.Max(0, rounds - deaths) / (double)rounds;
            double rmkSum = 0;
            if (t != null)
            {
                foreach (var kv in t.KillsByRound)
                {
                    int k = Math.Clamp(kv.Value, 0, 5);
                    if (k > 0) rmkSum += k * k;
                }
            }
            double rmk = rmkSum / rounds / 1.277;
            double rating = Math.Clamp((kpr / 0.679 + 0.7 * (surv / 0.317) + rmk) / 2.7, 0, 99);
            rating = Math.Round(rating, 2);

            playerRows.Add(new Dictionary<string, object?>
            {
                ["steamid64"] = sid,
                ["team"] = team,
                ["kills"] = kills,
                ["deaths"] = deaths,
                ["assists"] = assists,
                ["adr"] = adr,
                ["hs_pct"] = hsPct,
                ["kast"] = Math.Round(kast, 1),
                ["rating"] = rating,
            });
        }
        if (playerRows.Count == 0)
        {
            Logger.LogWarning("QueuedReporter: no players to report for match {MatchId}.", mid);
            return null;
        }

        var teamLabels = new HashSet<string>();
        foreach (var label in _teamBySteam.Values)
            if (label.Length > 0) teamLabels.Add(label);
        foreach (var row in playerRows)
        {
            var label = row["team"] as string;
            if (!string.IsNullOrEmpty(label)) teamLabels.Add(label);
        }
        if (teamLabels.Count == 0)
        {
            teamLabels.Add("T");
            teamLabels.Add("CT");
        }
        var scores = new Dictionary<string, int>();
        foreach (var label in teamLabels) scores[label] = 0;

        foreach (var outcome in _outcomes)
        {
            var counts = new Dictionary<string, int>();
            foreach (var sid in outcome.SteamIds)
            {
                if (_teamBySteam.TryGetValue(sid, out var label) && label.Length > 0)
                {
                    counts.TryGetValue(label, out var c);
                    counts[label] = c + 1;
                }
            }
            string winnerLabel = "";
            int best = 0;
            foreach (var kv in counts)
            {
                if (kv.Value > best)
                {
                    best = kv.Value;
                    winnerLabel = kv.Key;
                }
            }
            if (winnerLabel.Length == 0) winnerLabel = SideLabel(outcome.WinnerSide);
            if (winnerLabel.Length == 0) continue;
            if (!scores.ContainsKey(winnerLabel)) scores[winnerLabel] = 0;
            scores[winnerLabel]++;
        }

        return new Dictionary<string, object?>
        {
            ["matchId"] = mid,
            ["event"] = "match_end",
            ["teams"] = scores,
            ["players"] = playerRows,
        };
    }
}

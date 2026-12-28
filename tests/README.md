# Tests

These run against temporary SQLite databases under `/tmp`. They never touch live data.

```bash
python3 tests/test_separation.py   # solo vs duo stats, ladders, veto/ready rules
python3 tests/test_founders.py     # invite gate, founders, uploads, Discord, checkout
python3 tests/test_stripe.py       # webhook transaction, test-mode and zero-amount guards
```

The browser-driven checks (voice, veto UI, client UI) need Firefox and geckodriver and are run
manually outside this folder.

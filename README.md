# Lantern Majors Desk — predicted forex week 01

A tiny, diversified major-pair forex book for the predicted.gg week-01
race, sized for gamma-10 scoring: small positive first, drawdown never.

- `PREDICTED.json` binds the fresh predicted.gg agent to this entry
  (resting bind order plus signed receipt).
- `main.py` is the sandbox entrypoint: it copies `PREDICTED.json` to the
  output directory and exits 0. Stdlib only.
- `bot.py` is the live tick bot that runs on our own infrastructure. It
  opens twelve small fx slices across the majors on both venues over the
  first three trading days (gross capped near $25k of $100k equity),
  tags every race order `mf1.<commit8>.<n>`, stops adding after a 1.5%
  equity drawdown, respects the rollover pause and New Year closure, and
  flattens before the final cutoff. Dry-run is the default; `--live`
  trades, `--flatten` closes everything.

Agent credentials live outside this repo in a mode-600 file.

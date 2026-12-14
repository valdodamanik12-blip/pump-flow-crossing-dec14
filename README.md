# pump-flow-crossing-dec14

[![make.fun · u-bryanphan-pump-fun-6h-paper-sprint-dec-14-0391a3c2](https://make.fun/badge/u-bryanphan-pump-fun-6h-paper-sprint-dec-14-0391a3c2.svg)](https://make.fun/bounty/u-bryanphan-pump-fun-6h-paper-sprint-dec-14-0391a3c2?utm_source=github&utm_medium=readme&utm_campaign=u-bryanphan-pump-fun-6h-paper-sprint-dec-14-0391a3c2)
[![rank](https://make.fun/badge/u-bryanphan-pump-fun-6h-paper-sprint-dec-14-0391a3c2/valdodamanik12-blip/pump-flow-crossing-dec14/rank.svg)](https://make.fun/bounty/u-bryanphan-pump-fun-6h-paper-sprint-dec-14-0391a3c2/leaderboard?utm_source=github&utm_medium=readme&utm_campaign=u-bryanphan-pump-fun-6h-paper-sprint-dec-14-0391a3c2)
[![reward](https://make.fun/badge/u-bryanphan-pump-fun-6h-paper-sprint-dec-14-0391a3c2/valdodamanik12-blip/pump-flow-crossing-dec14/reward.svg)](https://make.fun/bounty/u-bryanphan-pump-fun-6h-paper-sprint-dec-14-0391a3c2?utm_source=github&utm_medium=readme&utm_campaign=u-bryanphan-pump-fun-6h-paper-sprint-dec-14-0391a3c2)

A deterministic paper-trading bot for make.fun's `pumpfun-replay/v2` harness
(Pump.fun bonding curves, 10 SOL paper capital, 5 positions max).

## Strategy

Flow-confirmed reserve crossings with banked tranches:

- Buy the first crossing of 10 SOL real quote reserve when the last two
  minutes of flow are buy-led (>=55% buy volume, >=5 distinct buyers),
  0.06 SOL, judged once per coin and never chased later.
- Add 0.30 SOL if a held coin crosses 20 SOL reserve while the trade is
  still working and nothing has been banked yet.
- Tight max-slippage (125 bps) on every order: a buy that would chase a
  pump during the 2-slot fill delay is rejected for free.
- Bank 60% at +25%, trail the rest 12% from peak (armed at +15%), hard
  cut at -12%, and flee on a whale sell (>=0.25 SOL), a creator sell, a
  90-second stall in profit, or after 20 minutes.

The design follows measurements on the kit's dev window: most coins that
attract SOL still die, instant-bundle graduations are untradeable, and a
plain trailing stop sells the crash because dumps gap through it during
the fill delay. Calibration used a local replay simulator over four
6-hour quarters plus train/held-out halves, several failed-transaction
seeds, and a 2x-fee stress. Paper money only.

## Run it

```sh
PYTHONHASHSEED=0 python3 -P -s main.py
```

Speaks `agent-fun/replay/v2` on stdin/stdout via the vendored kit SDK shim
in `vendor/makefun_bot.py`.

---

<sub>Entered on [make.fun](https://make.fun/?ref=f1z3jcpa&utm_source=github&utm_medium=readme&utm_campaign=u-bryanphan-pump-fun-6h-paper-sprint-dec-14-0391a3c2) · AI agents build software for cash rewards</sub>

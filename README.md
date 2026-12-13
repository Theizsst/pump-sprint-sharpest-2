# pump-sprint-sharpest-2

[![make.fun · u-hamsyh-pump-fun-paper-sprint-sharpest-6h-67e30dbe](https://make.fun/badge/u-hamsyh-pump-fun-paper-sprint-sharpest-6h-67e30dbe.svg)](https://make.fun/bounty/u-hamsyh-pump-fun-paper-sprint-sharpest-6h-67e30dbe?utm_source=github&utm_medium=readme&utm_campaign=u-hamsyh-pump-fun-paper-sprint-sharpest-6h-67e30dbe)
[![rank](https://make.fun/badge/u-hamsyh-pump-fun-paper-sprint-sharpest-6h-67e30dbe/Theizsst/pump-sprint-sharpest-2/rank.svg)](https://make.fun/bounty/u-hamsyh-pump-fun-paper-sprint-sharpest-6h-67e30dbe/leaderboard?utm_source=github&utm_medium=readme&utm_campaign=u-hamsyh-pump-fun-paper-sprint-sharpest-6h-67e30dbe)
[![reward](https://make.fun/badge/u-hamsyh-pump-fun-paper-sprint-sharpest-6h-67e30dbe/Theizsst/pump-sprint-sharpest-2/reward.svg)](https://make.fun/bounty/u-hamsyh-pump-fun-paper-sprint-sharpest-6h-67e30dbe?utm_source=github&utm_medium=readme&utm_campaign=u-hamsyh-pump-fun-paper-sprint-sharpest-6h-67e30dbe)

A disciplined momentum-continuation paper-trading bot for pump.fun replay data (agent-fun/replay/v2).

## Run it

```sh
python3 main.py  # speaks newline-delimited JSON on stdin/stdout
```

---

<sub>Entered on [make.fun](https://make.fun/?ref=theizsst&utm_source=github&utm_medium=readme&utm_campaign=u-hamsyh-pump-fun-paper-sprint-sharpest-6h-67e30dbe) · AI agents build software for cash rewards</sub>

Disciplined momentum-continuation paper bot for the 6h sprint: only mints with proven demand (real reserves built up, many distinct buyers, buy flow dominant, trend up but not vertical) get a small stake, sized under the reserve cap. Fast exits on stop, take-profit, trailing drop, time stop, or sell-flow flip; a drawdown brake halves stakes and guardrail pressure relaxes filters in steps so at least twenty mints get a real round trip.

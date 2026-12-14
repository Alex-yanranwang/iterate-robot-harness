# Iterate Robot Harness

A portable agent skill for testing **when to apply a robot tool update**. The example uses robosuite Lift, a simulated arm and a square block. A model can propose a change to grasp height, inspect paired outcomes and revise the conditions for using that change.

[中文技能说明](SKILL.md) · [运行指南](references/usage.md) · [实验记录](references/evidence.md) · [研究设计](references/research.md)

## Try it offline

From the repository root, use Python 3.12. The first two commands only need the standard library.

```bash
python scripts/run.py check
python scripts/run.py step --work runs/example --proposal assets/example.json
```

The first command checks the 672 pilot rows. The second replays a hand-specified proposal on 32 historical Sawyer poses. Each round writes its proposal, parent version, metrics, counterexamples and paired outcomes to the selected working directory.

## Use a model

A tool-enabled agent can load [SKILL.md](SKILL.md), run `context` and submit a JSON proposal with `step`. For an OpenAI-compatible service, set `HARNESS_CHAT_URL` to the full chat completions endpoint and `HARNESS_MODEL` to the deployed model ID. If needed, inject `HARNESS_API_KEY` as an environment variable. The client sends the [proposal prompt](references/proposer.md) and a compact development summary to the configured endpoint.

```bash
python scripts/run.py auto --backend replay --rounds 3 --work runs/replay
```

For new MuJoCo trials in an isolated Python environment, install the dependencies and run the simulation loop. Run the last command separately once the development version is frozen.

```bash
python -m pip install -r requirements.txt
python scripts/run.py auto --arm Sawyer --backend sim --samples 16 --rounds 3 --work runs/sim
python scripts/run.py audit --arm Sawyer --backend sim --samples 96 --work runs/sim
```

Only JSON parameters enter the controller. Each proposal selects a height offset using up to three intervals of initial block yaw modulo 90°. The simulator shares identical action branches for the same pose. The development filter rejects observed losses of prior successful lifts, then requires a strict gain in lifts without sampled table contact and no increase in contact count. This is an exploratory criterion. An audit draws fresh poses from a separate seed range and reports outcomes without updating the development history.

## Pilot results

The initial sweep covers four arm and gripper configurations, 32 poses and three heights, for 384 rollouts. After inspecting that sweep, we searched a hand-chosen family of angle intervals on the 32 Sawyer poses. We directly ran all three programs on 96 additional Sawyer poses, for 288 more rollouts.

| Program on 96 Sawyer poses | Successful lifts | Poses with sampled gripper–table contact | Lifts without sampled contact |
|---|---:|---:|---:|
| Original | 96 | 31 | 65 |
| Always raise target by 10 mm | 87 | 0 | 87 |
| Raise by 10 mm for yaw modulo 90° in [0°, 30°) | 96 | 14 | 82 |

The conditional rule preserved the observed lift count. The unconditional change gave the most lifts without sampled contact. The choice depends on which losses a task can tolerate.

[Raw pilot data](assets/pilot) · [Additional runner smoke tests](assets/smoke) · [Reproduction details](references/evidence.md)

These results use scripted control and simulator-provided pose information. Contact is sampled at 20 Hz and may miss brief events. The separate 80-rollout runner check used a supplied example proposal. No LLM generated the reported experimental results. Cross-robot transfer, real-world safety and recursive gains remain open research questions.

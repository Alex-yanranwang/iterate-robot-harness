# Lift 数据说明

以下是公开仿真中的探索性观察。任务在 robosuite 1.5.2、MuJoCo 3.3.7 上运行。使用手写程序和结构化位姿，评估时固定控制器与夹爪配置。每回合使用 90 个控制步，20 Hz。成功为最后一步稀疏奖励大于零，对应方块中心高出桌面 4 cm 以上。接触为稳定期之后 84 个控制步的步末是否曾观测到夹爪与桌面的接触，可能漏掉步间瞬时事件。它是代理指标。

## 最初的 672 个仿真回合

每台臂用相同编号的 32 个初态，比较三个抓取目标高度，见 assets/pilot 下按本体命名的 CSV。下表每格依次为提起成功、观测到触桌的回合数。两个计数可重叠。

| 配置 | 0 mm | +10 mm | +20 mm |
|---|---|---|---|
| Panda | 32，0 | 32，0 | 32，0 |
| Sawyer | 32，12 | 28，0 | 4，0 |
| IIWA | 32，0 | 32，0 | 32，0 |
| UR5e | 32，0 | 32，0 | 32，0 |

在看过数据后，人工选择方块初始偏航角作为条件。用 Sawyer 的 32 个开发初态在 5° 网格搜索区间，先减少丢失的提起成功，再增加提起且未观察到触桌的次数，再减少修改触发数。选出角度对 90° 取模处于 [0°,30°) 时提高 10 mm。脚本 conditional_lift.py 保留了选择过程。

| Sawyer 的 96 个新摆放 | 提起 | 观测到触桌 | 提起且未观测到触桌 |
|---|---:|---:|---:|
| 原始 | 96 | 31 | 65 |
| 全部提高 10 mm | 87 | 0 | 87 |
| 按角度决定 | 96 | 14 | 82 |

三版各执行 96 次。三份 new_ 文件中的初态已经用于报告，不能再作为未见测试。结构化姿态来自摆放真值。其余三台机械臂的开发表现已饱和；性能差别也混入了夹爪和控制器差异。

## 执行器的另外 80 个回合

assets/smoke 下的两个 JSON 文件保留了用 assets/example.json 做单轮开发与复测的记录。16 个新初态上，原版与条件版都提起 16 次，触桌记录从 4 次变为 1 次。另取 24 个新初态，两版都提起 24 次，触桌记录从 10 次变为 2 次。每个初态仅执行两个不同高度，程序在同一决策点复用等价分支。示例由人给定，模型未参与生成。两份记录只用来检查本地执行、分支共享、版本继承与独立复测流程。

数据可用于提出新问题。上述结果尚不能支持真机安全性、跨本体迁移、语言模型增益或递归改进的结论。

## 复现原始文件

在装好仿真依赖后，用独立的空目录作为当前工作目录，依次调用以下命令。把 SKILL_DIR 对应的环境变量设为本技能目录的绝对路径。脚本会在当前工作目录写 CSV。

```bash
python "$SKILL_DIR/scripts/paired_lift.py" --arm Panda
python "$SKILL_DIR/scripts/paired_lift.py" --arm Sawyer
python "$SKILL_DIR/scripts/paired_lift.py" --arm IIWA
python "$SKILL_DIR/scripts/paired_lift.py" --arm UR5e
python "$SKILL_DIR/scripts/conditional_lift.py" original
python "$SKILL_DIR/scripts/conditional_lift.py" raised
python "$SKILL_DIR/scripts/conditional_lift.py" conditional
python "$SKILL_DIR/scripts/verify.py"
```

CSV 中 x、y、z_start、z_final 使用米，yaw 使用弧度，height_mm 使用毫米。对方块的水平位置在正负 3 cm 内采样，偏航角在整圆采样。固定环境构建种子 13，开发种子 100–131，后续摆放种子 1000–1095。不同平台的模拟结果可能存在数值差异。

# AgentBus

> 借鉴 CAN 总线设计思想的去中心化多 Agent 协作核心 —— **当前是最小可运行原型(MVP),单进程内存版**,用于验证架构设计,尚未支持分布式部署。

设计动机与完整架构说明见 [`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md)。一句话概括:

> AgentBus 不调度 Agent 该做什么,它只保证消息被正确、按优先级、可信地传递——协作逻辑是 Agent 之间自组织涌现的结果,而不是中心节点强加的。

## 核心机制(对应 CAN 总线的四个设计)

| 模块 | 文件 | 类比 CAN 总线 |
|---|---|---|
| Topic Router | `agentbus/core.py` | 面向内容寻址,广播式通信 |
| Arbitration Engine | `agentbus/arbitration.py` | 逐位仲裁,高优先级无损抢占 |
| Validation Layer | `agentbus/validation.py` | 位填充 + CRC 校验 |
| Health Registry | `agentbus/health.py` | 错误计数器三态降级(Active/Passive/Off) |

## 快速开始

零第三方依赖,仅需标准库:

```bash
git clone <repo-url>
cd agentbus
python3 examples/demo.py
```

`demo.py` 会依次演示:

1. 发布订阅 + 结构校验(缺字段的消息会被拒收)
2. 资源仲裁与抢占(高优先级 Agent 插队,低优先级持有者被通知退让)
3. 健康状态机全流程:一个 Agent 持续产出低质量结果 -> 降级(Passive)-> 隔离(Off);
   随后自我修复、持续产出合格结果 -> 逐步恢复(Off -> Passive -> Active)

## 30 秒上手示例

```python
from agentbus import AgentBus, Message

bus = AgentBus()

# 注册一个 Agent,订阅感兴趣的 topic
bus.connect("reviewer", ["task.codereview.*"], handler=lambda msg: print("收到:", msg.payload))

# 另一个 Agent 发布消息,总线按 topic 广播给订阅者
bus.publish(Message(
    topic="task.codereview.request",
    payload={"file": "main.py", "diff": "+ print('hi')"},
    sender="dev",
    priority=2,
))
```

## 运行测试

```bash
python3 -m unittest discover -s tests -v
```

## 当前 MVP 的范围与限制

这是架构验证阶段的原型,**明确不包含**:

- 分布式/跨进程部署(当前 `publish` 是同步内存调用,没有网络传输层)
- 仲裁的"近似同步"机制(见 `docs/ARCHITECTURE.md` 第12节的开放问题——单机场景下没有网络延迟,仲裁顺序是确定的;分布式场景下这是最大的工程挑战,尚未设计)
- 权限/访问控制(任何 Agent 目前都能订阅任意 topic)
- 消息持久化(当前 `bus.log` 只是内存中的字符串列表,进程重启即丢失)

这些是路线图 v0.2+ 要解决的问题,欢迎在 Issue 中讨论优先级。

## 目录结构

```
agentbus/
├── agentbus/
│   ├── core.py          # AgentBus 主类,整合下面四个模块
│   ├── message.py        # 消息帧格式定义
│   ├── arbitration.py    # 优先级仲裁引擎
│   ├── validation.py     # 结构/语义校验层
│   └── health.py         # Agent 信任度状态机
├── examples/demo.py       # 端到端演示脚本
├── tests/test_core.py     # 单元测试(标准库 unittest)
└── docs/ARCHITECTURE.md   # 完整架构设计文档
```

## 协议

Apache-2.0,见 `LICENSE`。

# Motion Relay 的三组实验

[动作分类](MODEL.md)用的是 16 人的公开手腕数据。每次留出一个人做测试，按记录段数统计，准确率是 70.78%。每人权重相同，准确率就降到 65.09%。其中一人贡献了 245 段记录，另一人只有 6 段。

[断网模拟](https://weizechen020420-sketch.github.io/motion-relay/#delivery)用这 705 次分类结果测试发送顺序。[重试实验](RECEIVER.md)另外生成 72 条消息，在本机检查服务器写入成功但回执丢失时会不会重复入库。

[**打开双语演示**](https://weizechen020420-sketch.github.io/motion-relay/tour.html)　·　[回到技术路线](https://github.com/weizechen020420-sketch/engineering-portfolio/blob/main/PATH.md#中文导读)　·　[运行代码](README.md#run-locally)

## 交互实验索引

| 步骤 | 在网页上试什么 | 观察结果 |
| :--- | :--- | :--- |
| 01 测量 | [改变手环方向](https://weizechen020420-sketch.github.io/motion-relay/mount.html)，看两种算法的排名。 | 同一个动作，传感器方向变了，读数也会变。 |
| 02 分类 | [比较两种模型](https://weizechen020420-sketch.github.io/motion-relay/regression.html)，找出更容易认错的动作。 | 总分提高时，某一类动作的错误可能增多。 |
| 03 复核 | [调整人工复核名额](https://weizechen020420-sketch.github.io/motion-relay/forecast.html)，分别试 579 和 580。 | 模型拿不准时，还要考虑人能处理多少条。 |
| 04 传输 | [模拟丢失回执](https://weizechen020420-sketch.github.io/motion-relay/wire.html)，看第 1 条消息到底有没有入库。 | 设备没收到回复时，先确认服务端是否已保存，重发时要防止重复记录。 |
| 05 恢复 | [模拟更换设备](https://weizechen020420-sketch.github.io/motion-relay/backup.html)，切到中文，按顺序点完四步。 | 只复制数据库主文件可能漏掉两条消息。正确迁移后，应看到 3 条不同消息、0 条待确认、下个编号为 4。 |

## 什么时候保留先到先发

[切换发送顺序](https://weizechen020420-sketch.github.io/motion-relay/#delivery)。在每批模拟断网 20 秒的情况下，优先发复核请求，能让按时送达的复核请求从 189 条增至 225 条，却让按时送达且识别正确的自动结果从 182 条降到 171 条。假如你的首要目标是尽快给出正确的自动结果，这次就该保留先到先发的顺序。

## 继续深入

<details>
<summary><strong>看输入、模型与错误分析</strong></summary>

## 四个可以动手的实验

1. [信号](https://weizechen020420-sketch.github.io/motion-relay/#signal)　点击 **Still** 模拟静止，点击 **Clipped** 模拟超出量程。移动滑块，查看同一时刻的三轴读数。模型始终能找到最接近的一类，输入质量提醒可以让人先检查传感器。这三段都是合成波形。可在本地读取一段符合规格的公开样本。
2. [模型](https://weizechen020420-sketch.github.io/motion-relay/#model)　点击错分表的第一行最后一列。102 段上楼中，68 段被认成走路。把 **One center** 换成 **With cadence**，数字变成 31。新方案多算了七个时间间隔下的重复程度。它纠正 73 段，同时让 20 段由对变错。新方案需要另一批人验证。
3. [网络](https://weizechen020420-sketch.github.io/motion-relay/#network)　先点 31 再点 42。优先复核让第 31 条消息从等待 11 秒降到 3 秒，第 42 条从 5 秒变成 6 秒。系统规定最多等 5 秒，所以后者迟到了。这里单独用 72 条合成消息解释排队。
4. [整体结果](https://weizechen020420-sketch.github.io/motion-relay/#delivery)　把 705 段真实留人测试得出的判断放入模拟网络，选择 **Limited storage**。两种方案最终丢了 120 和 131 条。较短的队列也可能源于丢弃旧数据。

## 三个容易说错的数字

- **70.78%**　模型轮流把每个人留到测试阶段，按全部 705 段计分，答对 499 段。每个人权重相同则是 65.09%。节律实验提高到 78.30%，仍为探索结果。
- **83.70%**　把相似的两个候选动作交给人看，自动判定部分答对 339 段，分母只有 405 段。其余 300 段都需要复核。复核不等于已改对。
- **705 次一致**　将同一个模型用三种语言实现，检查它们给出的候选和复核标志能否对齐。三份代码也可能同时猜错。

## 设备偏了、动作没见过，还能相信结果吗？

[陌生动作实验](https://weizechen020420-sketch.github.io/motion-relay/shift.html)把原数据里剩下的 7 种动作单独拿出来测试。它们没有参加训练。默认门槛下 134 段里 21 段被错误放行，其中 11 段是把躺下误判为坐下。多加一个距离限制，误放行减少 3 段，代价是 9 段原本正确的自动结果要交给人看。页面显示的 15.67% 是陌生动作的错误放行比例。

[安装方向实验](https://weizechen020420-sketch.github.io/motion-relay/shift.html#orientation)对比 **Original** 和 **Y 180°**。模拟传感器坐标转向后，原模型答对的数量从 499 降到 213。只看加速度向量长度的模型在两种情况下都答对 473 段，稳定性更强，原本方向的成绩却差一些。这里转动了记录的坐标，没有真的把设备换到左手。

</details>

<details>
<summary><strong>看断网重试、缺失消息与接收端</strong></summary>

## 程序突然退出，没发完的消息怎么办？

[打开重启实验](https://weizechen020420-sketch.github.io/motion-relay/restart.html)。先看深色区域，那是程序重新启动时从硬盘读到的状态。下面的格子是这次实验结束时每条消息的结果。

1. **Offline exit（断网时退出）**　程序重新打开时，硬盘里还有 20 条待发消息。恢复联网后每秒能发两条，但每秒又来一条，所以排队还要持续一段时间。点第 41 条，它等了 6 秒，迟到 1 秒。第 42 条等了 5 秒，刚好合格。最终 72 条都到了，29 条迟到。
2. **Lost reply（回执丢失）**　接收端已存好第 7 条，发送端却没收到确认。两个地方都有这条消息，所以不能直接把两边数量相加。重发时沿用设备、会话和序号，接收端核对内容后回复 200，表示之前已经存过。切换 **Checkpoint** 可以查看全部六次重试。
3. **After delivery（确认后再次启动）**　选第二次重启，待发数仍是 0。新来的动作从第 73 条开始编号，前 72 条没有重新发送。

**面试时可以这样解释**　先把序号和消息一起存到本地数据库，收到确认才删除待发记录。回执可能丢失，所以同一条消息允许发多次，接收端负责识别重复。这样可以减少丢失和重复入库，但不能保证每条都准时。

这个实验真的让本机程序退出再启动。消息、故障时刻和秒数由程序设定，没有做设备断电或公网测试。在项目根目录运行 `python3 -B restart.py --check` 可以重新做三组实验，对照[英文说明](RESTART.md)查看细节。

## 一个真实的接收端实验

[第 7 条消息](receipt.json)在第 6 秒已经写入数据库，回执却丢了。第 7 秒重新发，接收端根据设备、会话和序号发现已有完全相同的记录，保留第一次的时间。测试共发出 78 次 HTTP 请求，数据库有 72 条不同事件。程序在本机传输，秒数来自模拟时钟。没有真实手表、远程云平台、患者数据或临床测试。

[查看完整复现命令](README.md#run-locally) · [公开数据与引用](MODEL.md#data-credit) · [相关工程方向](https://github.com/weizechen020420-sketch/engineering-portfolio/blob/main/PATH.md)

## 为什么两条上传成功，界面还是空的？

[点开缺号交接实验](https://weizechen020420-sketch.github.io/motion-relay/gap.html)，对比第 4 秒和第 5 秒。第 3 条最先到，第 2 条后来才到。系统按最早收到的那条计时，即使纽约刚好回拨时钟，也能在 5 个模拟秒后标出第 1 条缺失。它只提示核对，不跳号。最后一条如果丢失，需要对照发送端才能发现。

想了解完整过程，可以依次查看[备用程序接手](WIRE.md)、[恢复动作顺序](ORDERED.md)、[缺号检查](GAP.md)和[跨时区交接](HANDOFF.md)。这些都是本机实验，未接入真实手环。

## 最后一条没到，系统怎么知道？

[试算人工复核名额](https://weizechen020420-sketch.github.io/motion-relay/capacity.html)。把名额从 424 改到 425，看看为什么只差一个名额就能满足两项误判上限。[复现方法](CAPACITY.md)。

[调节走路占比](https://weizechen020420-sketch.github.io/motion-relay/mix.html)。先按“原始测试”，再按 80%。同一对模型，换一种动作比例，领先的一方就会变。模拟保持每类识别率不变。[计算与限制](MIX.md)。

[查看两次凌晨 1 点半的交班](https://weizechen020420-sketch.github.io/motion-relay/brief.html)。纽约时钟回拨时，同一条告警只算一次，接班人还能看见没处理完的故障。[复现步骤](BRIEF.md)。

[查看故障交接记录](https://weizechen020420-sketch.github.io/motion-relay/incidents.html)。连续两次查到同一个问题只记一笔，恢复后再次停滞才另记。可查看重启和两个进程同时写入的结果。[复现步骤](INCIDENTS.md)。

[检查中途停滞](https://weizechen020420-sketch.github.io/motion-relay/progress.html)。第 10 秒重发旧数据成功，接收端仍然只有一条。切换三个超时时间，比较告警差异。[复现步骤](PROGRESS.md)。

[检查首条数据是否到达](https://weizechen020420-sketch.github.io/motion-relay/arrival.html)。即使这次一条数据都没收到，也可以对照预先登记的清单发现超时。先看哪台还没传，再查有没有缺号。[复现步骤](ARRIVAL.md)。

[查看多设备交接清单](https://weizechen020420-sketch.github.io/motion-relay/fleet.html)。切换两个时间点，看哪些设备已经补齐，哪些还要跟进。S01 虽然收到了两条，但收到的是第 1 和第 3 条，不能判定收齐。[复现步骤](FLEET.md)。

[结束编号补发](https://weizechen020420-sketch.github.io/motion-relay/marker.html)演示了设备发出“共 3 条”后收不到回信怎么办。重启后能补发，接收端只存一份。收到回信时第 3 条动作可能还在路上。[查看复现步骤](MARKER.md)。

[打开末条核对](https://weizechen020420-sketch.github.io/motion-relay/session.html)。两组都收到 2 条，但结束编号分别是 2 和 3。只有第二组少了 1 条。切换三个步骤可以看到，接收端收齐和发送端收到回执之间可能有时间差。[复现实验](SESSION.md)使用模拟动作、真实本地数据库和独立传递的结束编号。

</details>

<details>
<summary><strong>看模型上线前的三次判断</strong></summary>

## 再做三个发布前判断

- [小型神经网络](https://weizechen020420-sketch.github.io/motion-relay/review.html#neural)　模型先看 67 个数字，中间用 16 个单元学习组合，最后给出 7 类动作的分数。总成绩从 552 段正确升到 578 段，但把走路认成上楼的错误从 15 次升到 21 次。把储存上限拉到 2,048 字节，压缩后的参数能放进去，原版放不下。这个计算只覆盖参数，实际运行还要另外用内存。
- [换 64 种消息顺序](https://weizechen020420-sketch.github.io/motion-relay/review.html#orders)　给一条准时的正确标签记 10 分，一条准时的复核请求记 3 分，其他结果暂记零分。普通断网场景有 46 次复核优先得分更高。切到存储受限，只剩 4 次。分值代表假设，64 次都来自同一组 705 条决定。
- [检查 AI 生成报告时可能写错的数字](https://weizechen020420-sketch.github.io/motion-relay/review.html#claims)　第一题选 **Reject**。三套代码输出一致，不能证明模型百分之百正确。点击 **Next example** 再选 **Accept**，看看证据能支持怎样的中英文表述。网页使用 20 个手写例子，Python 工具还可在本地接收新的结构化提案。

</details>

<details>
<summary><strong>看多设备、交班与发布实验</strong></summary>

- [8 条入库却只显示 2 条](https://weizechen020420-sketch.github.io/motion-relay/timeline.html) · [复现消息排序](TIMELINE.md)
- [多台手环共用接收端](https://weizechen020420-sketch.github.io/motion-relay/fair.html) · [比较轮流处理和连续处理](FAIR.md)
- [交班记录换个顺序](https://weizechen020420-sketch.github.io/motion-relay/order.html) · [检查 AI 判断是否一致](ORDER.md)
- [中途接手一次发布](https://weizechen020420-sketch.github.io/motion-relay/release.html) · [复核文件内容](RELEASE.md)
- [传感器方向](MOUNT.md) · [复核预算](FORECAST.md) · [数据库迁移](BACKUP.md) · [双语演示复现](TOUR.md)

</details>

动作识别使用公开的手腕运动记录。断网、时限和设备故障由实验模拟。结论仅适用于这里的实验条件。

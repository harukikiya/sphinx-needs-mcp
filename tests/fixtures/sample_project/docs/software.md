# ソフトウェア要件

```{swreq} 温度センサを読む
:id: SWR_001
:status: approved
:layer: driver
:tags: sensor
:refines: SYS_001

センサドライバは、温度センサから温度の生値を読み出すこと。
```

```{swreq} 測定の周期を守る
:id: SWR_002
:status: approved
:layer: service
:refines: SYS_001
:open_params: TBD-001 周期 1 秒は仮置き。解決時期: 段階4。

温度の測定は、1 秒の周期で行うこと。
```

```{swreq} 温度を CAN フレームに詰める
:id: SWR_003
:status: draft
:layer: service
:refines: SYS_002
:tbd_items: TBD-002 信号の配置は SYS.3 の DBC で決める。

通信サービスは、温度を CAN フレームに詰めること。
```

```{swreq} 古い送信方式
:id: SWR_004
:status: obsolete
:layer: service
:refines: SYS_002

この要件は SWR_003 に置き換えた。
```

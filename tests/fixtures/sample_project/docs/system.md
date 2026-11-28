# システム要件

```{sysreq} 温度を一定の周期で測る
:id: SYS_001
:status: approved

本システムは、ボード上の温度センサで温度を一定の周期で測ること。
```

```{sysreq} 温度を CAN で送る
:id: SYS_002
:status: approved

本システムは、測った温度を CAN で送信すること。
```

```{sysreq} 異常を LED で知らせる
:id: SYS_003
:status: draft

本システムは、センサの通信が失敗したとき、LED の点滅で知らせること。
```

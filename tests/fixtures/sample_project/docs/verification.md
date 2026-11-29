# ソフトウェア検証ケース

```{swverif} 温度センサの読み出しを確かめる
:id: SWV_001
:status: draft
:method: test
:environment: target
:verifies: SWR_001

実機で温度を読み出し、室温の範囲に入っていることを確かめる。
```

```{swverif} CAN フレームの中身を確かめる
:id: SWV_002
:status: draft
:method: test
:environment: host
:verifies: SWR_001, SWR_003

ホスト上で、温度が正しい位置に詰められていることを確かめる。
```

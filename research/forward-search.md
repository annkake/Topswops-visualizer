# 前向き DFS の追加実験

## 初期比較

同じ18ケースを250msと1,000msで比較した。全360試行が独立検証を通過した。両予算の主指標は `forward-led`、`hybrid-dfs`、`forward` の順だった。前向きDFS単独に対する `forward-led` の対応改善率は250msで +4.03%［−1.33%, +8.53%］、1,000msで +1.39%［−1.85%, +4.73%］だった。次の比較の基準には暫定で順位が最も高かった `forward-led` を選んだ。

現行 hybrid は広い逆ビームから開始する。125–250ms級の大規模ケースでは逆ビームで時間を使う一方、前向き主体の手法は早く良い順列を得た。初期比較の N=255・1,000ms では、`forward-led` は平均で約5,800万回の確定反転を処理した。この値には分岐間の反転と既知の参照列の再生が含まれる。 [初期比較](../benchmark/results/research-initial/index.html)

## 追加実験の結果

- **ラウンド内予算**。既定12,000に対し、3,000と36,000を同じ125msの tune ケースで比較した。3,000が首位だった。別の N・seed を使った150msの validation で、対応改善率は **+1.23%**［−1.30%, +3.92%］、29勝2分29敗。3,000を長めの予算で再確認する候補に残した。
- **親の再始動頻度**。`forward-focused` は `forward-led` の手法配分を保ち、恒等順列を親に選ぶ強制再始動を32ラウンドに1回にした。ほかのラウンドでは最良解と現在の探索解から従来どおり選ぶ。150msの validation では +0.39%［−1.38%, +2.14%］、20勝22分18敗だった。
- **作業配列の幅**。`--compact-forward` は前向き遅延割当DFSの盤面と深さごとの作業配列に符号付き16bitを使う。ベンチマークの N≤1,000 ではカードと未割当位置は −1,000〜1,000 に収まる。乱数順序と候補選択を共有し、50,000生成ノードの18ペアですべて最良順列・記録履歴・カウンタが一致した。探索速度比の幾何平均は0.981倍で、今回の測定では既定値を変える根拠が得られなかった。

時間固定の改善率と区間は、N等重みで集計した対応ペアの `1+score` の幾何平均比です。勝敗は生スコアで数えています。今回の結果を踏まえ、探索の既定値は従来どおりです。

## 再現する

短い比較には既存ランナーを使う。別のビルドで実行するときは新しい出力名を選ぶ。

```bash
make benchmark

python3 -m benchmark.benchmark --preset tune --time-limit-ms 125 \
  --variants benchmark/configs/forward_experiments.json \
  --out benchmark/results/forward-screen --resume
python3 -m benchmark.analyze --run benchmark/results/forward-screen

python3 -m benchmark.benchmark --preset tune --time-limit-ms 125 \
  --variants benchmark/configs/forward_focus.json \
  --out benchmark/results/forward-focus-screen --resume
python3 -m benchmark.analyze --run benchmark/results/forward-focus-screen

python3 -m benchmark.benchmark --preset validation --time-limit-ms 150 \
  --variants benchmark/configs/forward_focus.json \
  --variant baseline --variant led-3000 --variant focused \
  --out benchmark/results/forward-focus-validation --resume
python3 -m benchmark.analyze --run benchmark/results/forward-focus-validation

python3 -m benchmark.benchmark --preset tune --max-generated-nodes 50000 \
  --variants benchmark/configs/forward_experiments.json --variant forward --variant forward-compact \
  --out benchmark/results/forward-compact-nodes --resume
python3 -m benchmark.analyze --run benchmark/results/forward-compact-nodes --baseline forward
```

次は `led-3000` と `baseline` を作業時間に近い予算で再比較する。探索コードの追加改良では、親から固定するカード数と未割り当ての範囲を別々に制御した比較、および確定反転の経路再利用を調べる。

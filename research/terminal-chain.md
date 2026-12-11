# 停止盤面を引き継ぐ探索

恒等順列からの短時間探索には `terminal-dfs`、DFS 1ラウンド当たり3,000ノードを採用した。初期比較の首位だった前向き主体の DFS（`forward-led`）を対照とし、前回の追加実験で選んだ同じ3,000ノードにそろえた。

## 上界の測定から選んだ方針

最初の1秒比較で、`forward-led` の枚数・ラベル・厳密深さによる枝刈りは、N=15では1試行平均114,812・79,486・14,301回、N=256では213・1,656・0回だった。件数だけから各上界の速度効果は判定できない。今回は大きい N で早く良い解を得るため、既存の逆向き DFS の上界を保ったまま、長い反転列を直接構成する方法を比較した。[既存の集計](../benchmark/results/research-initial/1000ms/summary.json)

## 合成と枝刈りの根拠

m 枚の初期順列を p、S 手後の停止盤面を R とする。p のカード 1 を新しいラベル x > m と交換し、末尾に残りの新しいカードと 1 を並べる。元の最初の S 手では、先頭は常に 2〜m で、反転は先頭 m 枚に収まる。従って置き換えたカードは元の 1 と同じ位置をたどり、S 手後の盤面は R の先頭を x に替えて同じ末尾を付けたものになる。子のスコアは S に、その盤面から 1 が先頭に来るまでの手数を足せば得られる。候補の採用時には初期順列から全手を再生する。未使用の大きいラベルを昇順で末尾に足せば、中間解も目標 N の解として提出できる。

同じ枚数かつ同じ停止盤面を持つ2候補では、同じ拡張操作による追加手数が以後も一致する。この拡張群の中では累積スコアが小さい親を安全に捨てられる。異なる停止盤面をビーム幅で落とす判断はヒューリスティックで、最適解を保証しない。

1. 1枚から開始し、研究済みの4種類の末尾拡張で1〜3枚増やす。枚数ごとに停止盤面の重複を除き、累積スコア順で候補を残す。幅1で速く解を作り、時間があれば幅6でやり直す。操作ごとのラベル配置は [RESEARCH.md の §5.2](../RESEARCH.md) にある。
2. 残り時間では前向き主体の既存 DFS で順列を改良し、16ラウンドごとに最大4枚のランダムな貪欲拡張を挟む。この貪欲拡張と DFS のみを組み合わせた `chain-dfs` をアブレーションの対照とした。
3. 有望な中間解を随時返却可能にする。途中サイズでの全手再生は前回の最良値から約6%を超えて改善したときに行い、目標サイズではスコアを更新する候補を検証する。

## 同一予算での結果

各ペアで N・seed・恒等順列・経過時間制限を共通にし、直列で実行した。改善率は N を等重みにした `1 + score` の対応幾何平均比から求めた。95%区間は N ごとに seed ペアを再標本化したもの。勝敗は生スコアで数えた。以下の3実験の全266試行で出力順列の独立検証に成功した。

| ケース | 予算 | 対照 | 改善率［95%区間］ | 勝・分・敗 |
|---|---:|---|---:|---:|
| tune・6サイズ×3 seed | 250 ms | forward-led | +178.8%［+166.9%, +191.5%］ | 14・0・4 |
| validation・6サイズ×10 seed | 200 ms | forward-led | +409.8%［+395.8%, +424.3%］ | 60・0・0 |
| 同じ validation | 200 ms | chain-dfs | +33.3%［+29.2%, +37.6%］ | 54・0・6 |
| 別seedの確認・8サイズ×2 seed | 1,000 ms | forward-led | +421.0%［+409.2%, +433.3%］ | 12・4・0 |

1秒でのスコア中央値は N=7・8で両者とも既知最大の16・22、N=64で998→2,304、N=256で4,175→39,255.5、N=1,000で15,128→560,119だった。250msの N=15・16では新方式の中央値が両方とも従来を下回った。1秒の確認は各サイズ2 seedに限られる。小規模向けの切り替え条件、幅の最適値、30秒予算での順位は未確定。

結果のグラフとサイズ別集計は [tune](../benchmark/results/terminal-dfs-tune/report.html)、[validation](../benchmark/results/terminal-dfs-validation/report.html)、[1秒確認](../benchmark/results/terminal-dfs-confirm/report.html) にある。

## 実行

```bash
make benchmark
out=$(mktemp -d)
work/bin/topswops-benchmark 256 --benchmark --initial-only \
  --algorithm terminal-dfs --nodes 3000 --seed 1 --time-limit-ms 1000 \
  --metrics-json "$out/metrics.json"
python3 -m benchmark.verify 256 "$out/best.txt"
```

1秒比較の再現には次を使う。新しい計測は別の出力先に保存し、同じビルドでの中断は同じコマンドで再開できる。

```bash
python3 -m benchmark.benchmark --presets benchmark/configs/chain-confirm-presets.json \
  --preset chain-confirm --variants benchmark/configs/chain_dfs.json \
  --variant led-3000 --variant terminal-dfs --out benchmark/results/chain-local --resume
python3 -m benchmark.analyze --run benchmark/results/chain-local --baseline led-3000
```

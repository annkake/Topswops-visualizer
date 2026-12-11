# Topswops ベンチマーク

Linux / WSL、C++17 コンパイラ、Python 3.11 以降で実行できます。Python の追加パッケージは不要です。

## 実行方法

リポジトリのルートで実行します。`make benchmark` は基準ソルバーを `work/bin/topswops-benchmark` にビルドし、実際のコンパイラと引数、ソースとバイナリの SHA-256、Git commit を同じディレクトリのビルド情報に記録します。既定のフラグは `-O3 -std=c++17 -DNDEBUG` です。

```bash
make benchmark
python3 benchmark/benchmark.py --preset smoke --out benchmark/results/smoke01
python3 benchmark/analyze.py --run benchmark/results/smoke01 --baseline baseline
```

`report.html` はローカルで開けます。`summary.csv` に試行別の結果と計測値、`summary.json` に集計と各試行の全計測値、`analysis.json` に対応ペアの差、95%信頼区間、AUC、時系列を保存します。独立検証を通った試行を集計し、失敗・タイムアウト・未対応は件数と理由を表示します。

各試行は `runs/<variant>/<case_id>/attempt-<番号>/` で実行します。入力 JSON、標準出力、標準エラー、ソルバーの計測 JSON と最良順列、検証結果を保存します。マニフェストには CPU・OS・WSL・ビルド情報、予算、指定設定、採用設定、実行順の条件を記録します。比較に使う実行ファイルのコピーは出力先の `bin/` に保存します。正式な比較では既定の `--jobs 1` を使います。ケースごとに設定の実行順を反転します。

同じコマンドに `--resume` を追加すると、ケース一覧、設定、バイナリハッシュが一致し、出力ハッシュも一致する正常試行を再利用します。失敗、未対応、破損した出力は新しい試行ディレクトリで再実行します。設定・ケース・バイナリを変更するときは新しい `--out` を指定します。

## プリセットと予算

| プリセット | N の数 | 反復数 / N | 1ケースの時間 |
|---|---:|---:|---:|
| `regression` | 4 | 1 | 10ms |
| `smoke` | 6 | 1 | 1秒 |
| `quick` | 16 | 3 | 3秒 |
| `tune` | 6 | 3 | 5秒 |
| `validation` | 6 | 10 | 15秒 |
| `test` | 16 | 30 | 30秒 |

[`presets.json`](presets.json) と同じ形式のファイルを `--presets FILE` で指定できます。ケースの seed は `--master-seed`、プリセット名、N、反復番号から SHA-256 で生成し、`cases.json` に保存します。N=1〜4 は回帰用で、主指標と対応ペアの性能集計から除きます。

```bash
# quick の48ケースを短い時間で動作確認
python3 benchmark/benchmark.py --preset quick --time-limit-ms 25 --out benchmark/results/quick-check

# ノード数固定。時間予算も使う場合は --time-limit-ms を追加
python3 benchmark/benchmark.py --preset smoke --max-generated-nodes 100000 --out benchmark/results/nodes01
```

`--max-generated-nodes` だけで上書きするとノード数固定になります。`--time-limit-ms` も明示すると、先に達した予算で停止します。時間固定には既定で2秒のプロセス猶予を付け、ノード数固定には30秒の安全タイムアウトを設定します。必要に応じて `--process-grace-seconds`、`--node-timeout-seconds`、`--verification-timeout-seconds` で変更できます。

## 比較設定

[`experiments.json`](configs/experiments.json) の各 variant に `name`、`binary`、必要に応じて `config` と `args` を指定します。各パスは実験設定ファイルからの相対パス、または絶対パスです。既定の実験は同じソルバーでビーム幅1,000と128を比較します。

```json
{
  "variants": [
    {"name": "baseline", "binary": "../../work/bin/topswops-benchmark", "config": "baseline.json"},
    {"name": "forward", "binary": "../../work/bin/topswops-benchmark", "args": ["--algorithm", "forward-dfs"]}
  ]
}
```

設定 JSON に `algorithm`、`beam_width`、`pivot_limit`、`beam_extra_depth`、`dfs_round_nodes`、`diverse_beam` を指定できます。`args` の対応する CLI 引数で上書きできます。`pivot_limit` と `beam_extra_depth` を省略すると無制限になります。任意のバイナリに対応するビルド情報は `build_info` で指定できます。省略時はバイナリの隣の `<名前>.build.json` があれば読み込み、バイナリのハッシュと照合します。

対応手法は `hybrid`、`reverse-beam`、`wildcard-beam`、`forward-dfs`、`backward-dfs` です。単独ビームには正のビーム幅が必要です。`wildcard-beam` の N≥64 は未対応として記録します。対応ペアの比較は両設定で正常に検証できたケースを使います。

実験設定から一部を選ぶには `--variant NAME` を対象ごとに指定します。追加の研究モードと実験設定は [探索研究の手順](../research/README.md) にまとめています。

## ソルバー単体と計測定義

```bash
mkdir -p benchmark/results/direct01
work/bin/topswops-benchmark 63 --benchmark --initial-only --seed 123 \
  --algorithm hybrid --beam-width 1000 --time-limit-ms 1000 \
  --metrics-json benchmark/results/direct01/metrics.json
python3 benchmark/verify.py 63 benchmark/results/direct01/best.txt
```

直接起動では、保存先ディレクトリを用意します。指定した JSON の隣に `best.txt` が生成されます。標準出力も最良順列です。既存の出力ファイルは上書きできません。ベンチマークの初期プールは昇順順列1件から始まり、記録表、組み込み seed、checkpoint は読み込みません。`--initial`、`--records`、`--checkpoint`、`--exact` などの通常探索用引数との併用はエラーです。

- `generated_nodes` は枝刈り・重複排除前に受理した合法な子の数です。前向き DFS では未割り当てカードの割り当て、逆向き DFS とビームでは合法な逆反転を数えます。`--nodes` は既存のラウンド内 DFS 予算です。
- `expanded_nodes` は子の列挙を始めた親の数です。`forced_flips` は、前向き DFS 内の確定反転と、探索中の参照経路の再生・巻き戻しを数えます。解の検算での反転は含めません。厳密な逆向き深さ計算はキャッシュのヒット・ミス・保有状態数を別に記録します。
- 探索時間は初期化から、停止条件を検知して探索を中断するまでです。期限内に検算と採用を終えた記録だけを履歴に入れます。停止後の候補解放、出力を含むプロセス時間、Python の独立検証時間は別々に記録します。探索時間が予算を `max(50ms, 予算の5%)` より多く超えた試行は失敗です。OS のスケジューリングや単一処理の完了待ちで誤差が生じます。
- 記録更新履歴は階段関数として扱います。AUC は予算全体にわたる `log1p(score)` の平均で、時間とノードの両予算がある場合は時間を横軸にします。時間やノードが上限より早く終了した正常試行では、最終更新値を予算の終端まで維持します。
- 異なる手法では候補1件の計算量が異なります。ノード固定の結果は同じ近傍・探索手法の変更を評価する用途に適しています。短時間の動作確認用データから性能差を判断できる件数は得られません。

## 実装範囲

MVP、再開、独立検証、CSV / JSON / HTML 出力、層別対応ありブートストラップ、既存手法の単独実行に対応しています。評価係数・乱数範囲・枝刈り等の外部設定とアブレーション、詳細タイマー、Optuna は後続です。通常探索の評価式、近傍、理論上界、既定値は従来通りです。

`make test` で回帰テストを実行できます。追加テストには N=1〜4 の exact との照合、N=63/64 と999/1000、ノード固定の再現性、予算命中、タイムアウト・不正出力・再開、統計の架空データ検証を含みます。

記録順列からの1秒・30秒のOptuna調整、再開、採用設定の読み方は[記録更新用の実験手順](../research/record-tuning.md)にまとめた。

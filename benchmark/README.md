# Topswops ベンチマーク

Linux / WSL、C++17 コンパイラ、Python 3.11 以降で実行できます。Python の追加パッケージは不要です。

## solver_learning の比較

リポジトリのルートに `solver_improved.zip` と `solver_learning.zip` を置く。比較用のソースと実行ファイルは `benchmark/results/solver-learning/` 以下に展開・保存し、両版を `g++ -O3 -std=c++17 -DNDEBUG` でビルドする。

```bash
python3 -m benchmark.learning_compare --stage smoke
python3 -m benchmark.learning_compare --dry-run
python3 -m benchmark.learning_compare
python3 -m benchmark.learning_compare --stage standard --dry-run
python3 -m benchmark.learning_compare --stage standard
```

| ステージ | 既定条件 | 試行数 | 探索時間予算 |
| --- | --- | ---: | ---: |
| `screening`（既定） | N=31,39,50,63,64・幅128,10000・1秒・4 seed | 400 | 6分40秒 |
| `standard` | N=31,39,50,63,64,100,128,256,512・幅128,10000・30秒・12 seed | 2,160 | 18時間 |
| `long` | N=39・A/E・幅128・300秒・3 seed・記録開始 | 6 | 30分 |
| `persistence` | N=39・幅128・記録開始・4 seed | 12 | 10分 |

スクリーニングと標準はA〜Eを記録順列と途中盤面の両方で試す。1試行ずつ実行し、同じケースの開始順列とseedを各方式で共有する。実時間にはビルド、保存、独立再生、集計が加わる。`--dry-run` は試行数と総探索時間を表示する。途中盤面は現記録を所定の手数だけ再生して作り、開始手数からの増加、元の記録への到達、元の記録の更新を分けて集計する。N=39では例の1,347手の順列も開始記録の候補に含める。

| ID | 共通の固定点ビーム・全固定点・flat-beamに追加する設定 |
| --- | --- |
| A | `--pivot-limit 120` |
| B | `--pivot-limit 1500` |
| C | `--learning-search --learning-start 120 --pivot-limit 120 --proof-nodes 0` |
| D | `--learning-search --learning-start 120 --pivot-limit 1500 --proof-nodes 0` |
| E | `--learning-search --learning-start 120 --pivot-limit 1500 --proof-nodes 20000 --proof-every 8` |

C〜Eでは幅のほかに1回のビームあたり200万生成子の上限があり、A・Bにはこの上限がない。`--uncapped` を付けるとC〜Eの上限を0（無制限）にした補助比較を別フォルダに保存する。探索が停滞したと判定する既定値は32ラウンド。Learning Searchの `pivot-limit` は最初の120手から拡張できる範囲の上限で、単独で起動して値を省略した場合は4096。従来方式は選んだラウンドによって120・400・1500でさらに上限を絞る。Learning Searchは最大範囲を親の手数でも制限する。

```bash
# 長時間実験の構成だけ確認。実行するときは --dry-run を外す
python3 -m benchmark.learning_compare --stage long --n 39 63 64 \
  --methods A D E --width 512 2048 --time-ms 300000 --repeats 3 --starts records --dry-run
# 1項目だけをEから変更
python3 -m benchmark.learning_compare --stage sweep --parameter proof-nodes
python3 -m benchmark.learning_compare --stage sweep --parameter learning-beam-nodes --values 2000000 0
python3 -m benchmark.learning_compare --stage persistence
```

個別比較の既定値は `pivot-limit` が120/400/1500/4096/10000、`proof-nodes` が0/2000/20000/200000、`proof-every` が1/8/32、`learning-stall` が8/32/128、`learning-beam-nodes` が500000/2000000/0、`split-bound` と `reachable-bound` が0/1。`proof-cache` は0/250000で部分木キャッシュの有無を比較でき、`learning-start` は120/1500で遅延拡張と最初から上限まで使う設定を比較できる。スイープの比較基準は最初の値。起点管理・未訪問優先・成果に基づく選択は実装上ひとまとまりで、A対C等で組み合わせの効果を測る。D対Eは証明と証明結果の使用をまとめて比較し、`proof-cache 0` でも証明済み起点やprefixの再利用は行われる。

各幅・開始条件・時間の `report.html` に、最終スコア、更新回数、更新に成功した試行での到達時間、対応勝敗と95%区間が出る。対応比較は全体とN≤63（Wildcard）・N≥64（具体盤面）を集計する。`summary.csv` に生成速度の元データ、RSS、起点訪問数と再訪率、証明成功・未完了・キャッシュヒット・ノード数、pivot拡張と最終値を出す。再訪率は `(総訪問−異なる起点の訪問)/総訪問`。異なる親における同じ `(cut,k)` は別に数える。証明済みprefixと起点数は最終時点で列挙されていた参照順列に対する値で、その参照順列は `metrics.json` に残す。親の更新直後は参照順列と最高順列が異なることがある。prefixで一括除外され、そもそも列挙されなかった起点は証明済み起点数に含まれない。証明部分だけの経過時間はZIP版に計測値がない。時間切れにより途中で終了した証明は、完了した未完了判定のカウンタに含まれない場合がある。

永続保存の実験は同じLearning Searchと状態保存関数を呼ぶ専用ドライバを使う。60秒連続と、30秒の共有前半から同じ検証済み順列を受け継いで30秒再開する2方式を比較する。後半のseedは両方式で同じ。状態を読み込む再開と、新しく探索情報を作る再開で、スコア・復元されたキャッシュと起点統計・読込時間・保存時間を記録する。探索予算から保存・読込時間を分け、`process_elapsed_ms` でそれらを含む時間も記録する。定時の中間保存は行わず、各区間の終了時に保存する。乱数状態やDFS・ビーム途中状態の復元は行わない。親が変わっていれば部分木キャッシュのみ復元される。分割方式の `learning` と `improvements` は後半の値で、前半のJSONも別に保持する。

各試行の順列は独立再生を通過したものを集計する。Ctrl+Cで中断した場合は同じコマンドで再開する。入力、バイナリ、設定、出力ハッシュを照合し、完了済みの試行・区間を再利用する。条件を変更する場合は `--out` で新しい出力先を指定する。

### 大規模Nの追加スクリーニング

`large-screening` はN=100,128,256,512、A/C/E/F、ビーム幅128と10000、各4 seed、1秒と30秒で、記録開始と途中盤面からの再構築を別々に比較する。途中盤面は開始記録を128手再生したところを使う。全方式で `--algorithm fixed-point-beam --all-fixed-points --flat-beam` を共通にする。対象サイズはすべて具体盤面の逆探索。Wildcardの実験は既存の `screening` 等の盤面方式別集計で確認できる。

```bash
# 試行数と時間予算の確認
python3 -m benchmark.learning_compare --stage large-screening --dry-run
# まずN=512を1秒で比較
python3 -m benchmark.learning_compare --stage large-screening --n 512 --time-ms 1000
# N=512だけ1秒・30秒の両方を比較
python3 -m benchmark.learning_compare --stage large-screening --n 512
# 全サイズを比較
python3 -m benchmark.learning_compare --stage large-screening
```

| 対象 | 試行数 | 探索時間予算 |
| --- | ---: | ---: |
| N=512、1秒のみ | 64 | 1分4秒 |
| N=512、両予算 | 128 | 33分4秒 |
| 全4サイズ、両予算 | 512 | 2時間12分16秒 |

出力先は `benchmark/results/solver-learning/large-screening/large-screening/n<N>/{records,recovery}/w<幅>/<予算>ms/`。初回に全4サイズの開始記録を保存し、N=512を最初に実行する。同じ出力先でN=512だけの実行から全サイズに広げると、条件とハッシュが一致する完了試行を再利用する。探索時間のほかにビルド、独立再生、集計の時間がかかる。

Fは120手に固定したLearning Searchに、`--proof-nodes 20000 --proof-every 8 --proof-horizon 120` を追加する。Eは `--pivot-limit 1500 --learning-start 120 --learning-stall 32 --proof-nodes 20000 --proof-every 8 --proof-horizon 1500` を使う。C・E・Fのビーム上限は1回200万生成子で、`--uncapped` で解除できる。レポート冒頭の重点比較はF−CとF−Eの対応勝敗・平均差・95%区間を表示する。F−Cは固定pivot時の証明探索の効果を測る。F−Eではpivotの適応拡張と、それに対応する証明対象範囲が変わる。A対C・A対F・A対Eは総合比較に出る。記録更新率は検証に通った試行のうち開始時の記録を上回った割合で、途中盤面からの相対改善率は `100 × (最高スコア − 開始スコア) / 開始スコア` とする。

```bash
# 証明時間と記録採用時の内部検算を測る補助比較
python3 -m benchmark.learning_compare --stage large-screening --measure-timing --n 512 --time-ms 1000
```

通常の比較はZIPからビルドしたソルバーの標準計測を使用し、`verification_elapsed_ms` に時間枠外の独立再生を記録する。`--measure-timing` は作業ディレクトリのソースにだけタイマーを挿入し、全方式を同じ計測用バイナリで比較する。出力は別の `large-screening-timing/` に保存する。`proof_elapsed_ms` は証明呼び出しの経過時間からその中での内部検算を差し引いたもの。`internal_verification_elapsed_ms` は候補を記録として採用する直前の検算。`search_other_elapsed_ms` は時間枠から両者を除いた残りで、起点管理や初期化なども含む。内部検算は固定時間比較の探索時間枠に含まれる。

## solver_improved の比較

リポジトリのルートに `solver.zip` と `solver_improved.zip` を置いて実行する。両ZIPのソースを作業出力内に展開し、同じ `g++ -O3 -std=c++17 -DNDEBUG` でビルドする。ZIP、ソース、バイナリのSHA-256とコンパイラを記録する。

```bash
python3 -m benchmark.improved_compare --smoke
python3 -m benchmark.improved_compare
python3 -m benchmark.improved_compare --suite ablations
```

| 実行 | 内容 | 直列での探索時間の目安 |
| --- | --- | ---: |
| `--smoke` | 同梱C++テスト、10万生成ノードで旧版・改良版の機能無効時・flatの最良順列と探索統計の一致、全設定の40 ms試走 | ビルド込みで数十秒 |
| 既定の `core` | N=31, 39, 50, 63, 64, 100, 128, 256, 512。旧版と改良版の `--flat-beam` を幅128と10,000で比較 | 約7時間26分 |
| `--suite ablations` | N=31, 39, 50, 63。flatを基準に、証明探索・分割上界・到達可能性上界を別々に追加。持ち越し時の固定巡回と適応選択も直接比較 | 約4時間58分 |

本計測は各N・各設定で12 seedを用い、1秒と30秒を別試行として実行する。全部の設定が同じ初期順列・seed・時間予算を使う。ケース内の設定順はseedごとに巡回し、1試行ずつ実行する。各バイナリで全固定点、固定点ビーム、切断上限120を共通にする。証明探索の候補は同梱READMEの20,000ノード・8ラウンドごと・切断上限64を使う。適応選択の直接比較では両設定に履歴枠と `carry` を指定する。

`records` は起動時の記録表の順列から開始する。N=39では提供された1,347手の順列も比べ、手数の高い方を採る。`recovery` は同じ順列の先頭を途中まで再生した盤面から開始する。前者で記録更新、後者で別の序盤を再構成する力を測る。それぞれ単独なら `--starts records` または `--starts recovery` を指定できる。初期盤面は最初の実行で固定する。

出力先は `benchmark/results/solver-improved/{smoke,core,ablations}/`。各ケースの最良順列をPythonで独立再生し、時間制限・設定・履歴を検証する。証明探索で設定範囲を打ち切った試行は `exhausted` として保存し、その時点の最高値を比較する。レポートは各開始条件・予算の `report.html`、対応勝敗と95%区間は `analysis.json`、各試行の記録差と証明カウンタは `summary.csv` に出る。記録に到達した回数と記録を超えた回数はレポート内でそれぞれ確認できる。95%区間は測定したNと初期順列を固定して、対応seedを再標本化したもの。

Ctrl+Cで中断したら同じコマンドを再実行する。マニフェストと出力ハッシュが一致した正常試行を再利用する。本計測では他の重い処理との同時実行を避ける。`--out` を指定すれば、別のバイナリやseed集合で独立した比較を保存できる。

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

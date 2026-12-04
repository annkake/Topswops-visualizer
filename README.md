# Topswops Visualizer

Topswops の反転操作・固定点・初期順列の最適性を可視化します。先頭が k なら先頭 k 枚を反転し、先頭が 1 になるまでの手数をスコアとします。

## 起動

```sh
python3 -m http.server 8000 --bind 127.0.0.1
```

http://localhost:8000 を開きます。HTMLの直接起動は非対応。GitHub Pagesではリポジトリのルートを公開してください。外部ライブラリ・ビルドは不要です。

## 記録グラフ

ビジュアライザには `records.tsv` から読み込んだ「各 N の登録最高スコア」の概要グラフを追加しています。

- 横軸：カード枚数 N
- 縦軸：登録最高スコア（線形 / 対数 `log10(score+1)` を切り替え可能）
- 緑破線：N²、茶点線：φᴺ（φ=(1+√5)/2）。漸近下界 Ω(N²) と上界 O(φᴺ) の比較用曲線であり、係数1の点ごとの厳密な上下界ではありません。
- 表示範囲「記録付近」は指数曲線を上端でクリップし、「全曲線」は指数曲線まで表示（切替時に対数を選択）。
- オレンジの点：現在表示中の N
- 黒い点：カーソルを合わせている N
- グラフをクリック：その N の登録順列を読み込み

21枚以下は確定最大値、22枚以上は `records.tsv` に登録されている最高記録として表示します。

## 記録の管理・探索

`records.tsv` が公開記録の正本です。N=1〜512 の各行に N、スコア、順列を保存します。登録記録は世界記録を保証しません。

```sh
g++ -O3 -std=c++17 -Wall -Wextra -Wpedantic topswops.cpp -o topswops
g++ -O3 -std=c++17 -Wall -Wextra -Wpedantic chain_seeds.cpp -o chain_seeds
python3 search.py 50 --beam-width 1800 --rounds 160
# 無期限探索の場合（Ctrl+C で探索を終了して結合へ）
python3 search.py 50 --beam-width 1800 --forever --checkpoint best50.txt
```

`search.py` はビーム探索終了後、最終順列を再計算して記録に取り込み、lift を伝播し、続いて `chain_seeds` で全Nの結合探索を1回実行します。結合には1枚追加、論文の8枚追加テンプレート、終了状態への適応、3枚追加全探索を使用します。結合結果も全件再検証し、記録が悪化しない場合だけ原子的に更新します。結合に失敗した場合も、先に保存したビーム探索結果は残ります。結合では全512件を再生・検証するため、記録の手数が大きくなると終了後の処理にも時間がかかります。探索中の最初の Ctrl+C は探索の正常終了を要求します（POSIX/WSL）；結合中の Ctrl+C は結合を中止します。別の探索と同じチェックポイントを共有しないでください。`--records PATH`、`--initial FILE`、`--seed S`、`--nodes B`、`--checkpoint FILE` に対応します。自動連携は `search.py` 経由で行い、従来の `./topswops` 単体実行は変更していません。

探索プログラムは作業ディレクトリの `records.tsv` を読み込み、指定Nの登録順列を探索候補に加えます。既存の探索手法と追加の探索候補も維持しています。`--records PATH` で別の表を指定できます。`--initial FILE` で任意の順列も指定できます。チェックポイントは順列だけのテキストファイルで、正本とは別のパスを指定してください。同じチェックポイントを複数プロセスで使わないでください。

取り込み時に実際の反転回数を再計算し、登録値を厳密に上回る場合だけ更新します。複数ファイルの一括取り込みも可能です。

```sh
python3 records.py import best50.txt best51.txt
python3 records.py show 50 > initial50.txt
```

小さいNの改善は、先頭に N+1 を置き元の順列を逆順にする持ち上げによって、より大きいNにも改善がある場合に伝播します。同点の順列は従来のものを維持します。表は全件検証後、排他ロックを取得した更新処理で原子的に置換します。強制終了で `records.tsv.lock` が残った場合は、更新中のプロセスがないことを確認してから削除してください。探索・更新は信頼できるローカル作業ディレクトリで実行してください。

```sh
git add records.tsv
git commit -m "Update verified Topswops records"
git push
```

GitHub Pagesへの反映後、全閲覧者が更新された記録を利用できます。公開サイトから任意の利用者が正本を書き換える機能はありません。

## カード表示

N≤50 は従来の10列表示、N≥51 は画面幅に合わせて列数を増やすコンパクト表示に自動で切り替わります。カード領域の高さには上限があり、収まらないカードは枠内でスクロールして確認できます。カードの順序や固定点・反転範囲の色分けは従来どおりです。大きいNでは描画負荷を抑えるため移動アニメーションを省略しますが、反転操作・再生・グラフは維持します。新しい順列を生成するとカード領域のスクロール位置が先頭に戻ります。

## 判定

- N≤21 は確定最大値と比較します（前版の参照値、2026-12-04時点）。
- N≥22 は登録記録を下回る場合は非最適、同点・上回る場合は原則として数学的な最適性未確定です。
- 初期順列に2番目以降の固定点がある場合は、逆向きの1手を付け加えられるため非最適です。

固定点は1始まりの位置と値が等しいカードです。青色で表示し、グラフの横軸は反転枚数グラフと同期します。反転回数の固定上限はありませんが、端末のメモリ容量には依存します。入力は4,096文字、Nは512までです。記録スコアはJavaScriptの安全な整数範囲内です。

## 構成・テスト

- `index.html` / `styles.css`：画面とスタイル
- `app.js` / `charts.js`：UI・グラフ
- `simulation.js`：シミュレーション・固定点・履歴管理
- `records.js`：記録読み込み・最適性判定
- `records.tsv` / `records.py`：公開記録と検証・更新CLI
- `topswops.cpp`：探索プログラム
- `chain_seeds.cpp`：終了状態を利用する結合探索
- `search.py`：探索終了後の検証・記録更新・結合探索を連携

```sh
npm test
python3 -m unittest discover -s tests -p 'test_*.py'
python3 records.py check
```

## 参考資料

- [Morales & Sudborough, A quadratic lower bound for Topswops (2010)](https://doi.org/10.1016/j.tcs.2010.08.011)
- [OEIS A000375](https://oeis.org/A000375)
- [Ben Chaffin — Topswops](https://benchaffin.com/topswops/topswops.html)
- [AZsPCs — Topswops Final Report](https://azspcs.com/Contest/Cards/FinalReport)

初期記録は既存ビジュアライザと探索コードの公開解・派生候補から構成し、スコアを検証しています。

前回の結合改善版の記録は N=512 で154,014手です。今回の画面更新用ZIPには `records.tsv` を含めていません。手元の記録を上書きせず、現在の `records.tsv` を維持して新しいコードを導入してください。

## 公開サイトでグラフが表示されない場合

`index.html`, `bootstrap.js`, `app.js`, `charts.js`, `simulation.js`, `records.js`, `styles.css`, `records.tsv` を同じ公開ディレクトリに配置し、Ctrl+F5 で再読み込みしてください。`records.tsv` は既存の最新記録を維持してください。画面に取得エラーが出た場合は記録ファイルの配置・HTTPステータスを確認し「記録を再取得」を押します。`records.py check` でローカルの整合性も確認できます。グラフ描画失敗と記録取得失敗は区別し、前者だけでは生成を無効にしません。

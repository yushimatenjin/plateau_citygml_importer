# PLATEAU CityGML Importer for Blender

PLATEAUのCityGMLファイルをBlender 4.0以降に直接インポートするアドオンです。

## 概要

国土交通省が提供する [PLATEAU](https://www.mlit.go.jp/plateau/) の3D都市モデル（CityGML形式）を、Blenderにワンクリックでインポートできます。建物・地形・道路などのカテゴリ自動検出、LODフィルタリング、ZIP直接読み込み、テクスチャ自動設定、WGS84座標変換に対応しています。

## 機能

- **GML / XML / ZIP 直接インポート** — ZIPファイルを展開せずにそのまま読み込み可能
- **PLATEAUカテゴリ自動検出と選択UI** — 建物（bldg）、地形（dem）、道路（tran）、橋梁（brid）などを自動判別し、インポート対象を選択可能
- **LOD 3モードフィルタ** — LOD2を「除外」「含める」「のみ」の3段階で制御
- **カテゴリ別件数制限** — 大規模データセットでもカテゴリごとにインポート数を制限可能
- **テクスチャ + マテリアル自動設定** — Principled BSDFノードでテクスチャを自動適用
- **カテゴリ別コレクション整理** — インポートしたオブジェクトをカテゴリごとのコレクションに自動整理

## インストール

1. [Releases](../../releases) ページから `plateau_citygml_importer.zip` をダウンロード
2. Blenderを開き、**Edit > Preferences > Add-ons > Install...** をクリック
3. ダウンロードしたZIPファイルを選択してインストール
4. アドオン一覧で **"PLATEAU CityGML Importer"** にチェックを入れて有効化
5. **File > Import > PLATEAU CityGML (.gml/.xml/.zip)** からインポート実行

## 使い方

1. **File > Import > PLATEAU CityGML** を選択
2. ファイルブラウザでGML、XML、またはZIPファイルを選択（複数選択可）
3. インポートダイアログでオプションを設定:
   - **カテゴリ選択**: インポートするPLATEAUカテゴリを選択
   - **LODフィルタ**: LOD2の取り扱いを設定
   - **件数制限**: カテゴリごとのインポート上限を設定
4. 「Import」ボタンをクリックしてインポート開始
5. 進捗はBlenderのステータスバーに表示されます

## 対応カテゴリ

| カテゴリ | 要素名 | 説明 |
|---------|--------|------|
| 建物 | `bldg:Building` | 建築物 |
| 地形 | `dem:ReliefFeature` | 数値標高モデル |
| 道路 | `tran:Road` | 道路 |
| 橋梁 | `brid:Bridge` | 橋梁 |
| その他 | 各種要素 | 都市設備、植生など |

## 動作環境

- Blender 4.0 以降
- Python 3.10 以降（Blender内蔵Python）

# MAFF FudePolygonExporter

農水省筆ポリゴン（GeoJSON）から選択した各ポリゴン構成点座標を **平面直角座標系 CSV** でエクスポートする QGIS プラグインです。

---

## 機能概要

| 機能 | 内容 |
|------|------|
| GeoJSON 読み込み | 農水省筆ポリゴン GeoJSON をレイヤとして読み込み・マップ表示 |
| 地物選択 | クリック（単体）またはドラッグ（矩形）で対象ポリゴンを選択 |
| 頂点抽出 | 各ポリゴン外周頂点を抽出（閉合重複点は除外） |
| 附番順序 | 北東頂点（測量X最大かつY最大）を始点に時計回りで連番付番 |
| 座標変換 | QGIS の (x=easting, y=northing) を測量座標 (X=northing, Y=easting) に交換 |
| CSV 出力 | 点名・X座標・Y座標の3列、UTF-8 BOM 付き |
| ポイントレイヤ | エクスポートと同時に頂点をポイントレイヤとしてマップに追加表示 |

### CSV 出力形式

```
点名,X座標,Y座標
c4f_001,36123.456,−12345.678
c4f_002,36120.123,−12340.234
...
```

- **点名**: `polygon_uuid` 先頭 3 文字 + `_` + 3 桁連番（ポリゴンごとに 001 リセット）
- **X座標**: 平面直角座標系の northing（小数点以下 3 桁）
- **Y座標**: 平面直角座標系の easting（小数点以下 3 桁）

---

## 動作要件

| 項目 | バージョン |
|------|-----------|
| QGIS | 3.10 以上 |
| Python | 3.6 以上（QGIS 同梱） |
| 対応 OS | Windows / macOS / Linux |

---

## インストール

### ZIP からインストール（推奨）

1. [Releases](https://github.com/chosashi5884/MAFF_fude_polygon_exporter/releases) から最新の `fude_polygon_exporter.zip` をダウンロード
2. QGIS メニュー →「プラグイン」→「プラグインの管理とインストール」
3. 「ZIP からインストール」タブ → ZIP ファイルを選択 →「プラグインをインストール」

### 手動インストール

```
# Windows
%APPDATA%\QGIS\QGIS3\profiles\default\python\plugins\

# macOS / Linux
~/.local/share/QGIS/QGIS3/profiles/default/python/plugins/
```

上記ディレクトリに `fude_polygon_exporter/` フォルダを配置し、QGIS を再起動してください。

---

## 使い方

### 起動

QGIS メニューバー →「ベクタ」→「筆ポリゴン CSVエクスポート」

または、ツールバーのアイコン（緑背景・田畑マーク）をクリック

---

### 操作手順

#### ① GeoJSON ファイルの読み込み

「参照」ボタンで農水省筆ポリゴンの GeoJSON ファイルを選択し、「レイヤとして読み込む」をクリックします。  
マップがそのレイヤの範囲に自動ズームします。

> 農水省筆ポリゴンは [農林水産省オープンデータ](https://www.maff.go.jp/j/tokei/porigon/) からダウンロードできます。

#### ② 地物選択

「▶ 選択ツール ON」をクリックしてツールを有効化し、マップ上で操作します。

| 操作 | 動作 |
|------|------|
| クリック | 単体のポリゴンを選択 |
| ドラッグ | 矩形範囲内のポリゴンを一括選択 |
| Shift + クリック / ドラッグ | 選択に追加・切替 |

選択件数はダイアログ内にリアルタイム表示されます。

#### ③ 出力 CSV ファイル

「参照」ボタンで保存先と CSV ファイル名を指定します。

#### エクスポート

「エクスポート」ボタンをクリックすると：

- 指定パスに CSV ファイルを保存
- 抽出した頂点を `ファイル名_点` という名前のポイントレイヤとしてマップに追加

---

## 座標系について

| 軸 | QGIS 内部 | 測量（平面直角）| 意味 |
|----|-----------|----------------|------|
| X  | x         | Y              | 東方向 (easting) |
| Y  | y         | X              | 北方向 (northing) |

プロジェクトの CRS を出力したい平面直角座標系（例: `EPSG:6677` 第9系）に設定してください。  
GeoJSON（WGS84 / EPSG:4326）からの座標変換はプラグインが自動で行います。

---

## ファイル構成

```
fude_polygon_exporter/
├── __init__.py                 # QGIS プラグインエントリーポイント
├── fude_polygon_exporter.py    # メインロジック・UI
├── icon.svg                    # プラグインアイコン
├── metadata.txt                # プラグインメタデータ
└── README.md                   # このファイル
```

---

## ライセンス

[GNU General Public License v2.0](https://www.gnu.org/licenses/gpl-2.0.html)

---

## 貢献・バグ報告

Issue・Pull Request は [GitHub リポジトリ](https://github.com/chosashi5884/MAFF_fude_polygon_exporter) までお願いします。

---

## 更新履歴

### 1.0.0
- 初回リリース
- GeoJSON 読み込み・地物選択・CSV エクスポート・ポイントレイヤ表示

# -*- coding: utf-8 -*-

# Copyright (C) 2026 Kobayashi Land and House Investigator Office
#
# This program is free software; you can redistribute it and/or modify
# it under the terms of the GNU General Public License as published by
# the Free Software Foundation; either version 2 of the License, or
# (at your option) any later version.
#
# This program is distributed in the hope that it will be useful,
# but WITHOUT ANY WARRANTY; without even the implied warranty of
# MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE.  See the
# GNU General Public License for more details.
#
# You should have received a copy of the GNU General Public License
# along with this program; if not, write to the Free Software
# Foundation, Inc., 51 Franklin Street, Fifth Floor, Boston, MA  02110-1301, USA.

"""
MAFF_FudePolygonExporter
農水省筆ポリゴン 頂点座標 CSV エクスポート プラグイン

処理概要:
  1. GeoJSON ファイルを読み込み、レイヤとして追加・表示
  2. マップ上でクリック / ドラッグ矩形により地物を選択
  3. 各ポリゴンの外周頂点を抽出（重複終点は除外）
  4. 時計回りに並び替え、北東頂点（測量X最大かつY最大）を始点とする
  5. 平面直角座標系で X=北方向(northing), Y=東方向(easting) に変換して CSV 出力
     + 抽出頂点をポイントレイヤとしてマップに表示
     点名: polygon_uuid 先頭3文字 + "_" + 3桁連番（ポリゴンごとに001リセット）
"""

import os
import math
import csv
import contextlib

from qgis.PyQt.QtCore import Qt, pyqtSignal
from qgis.PyQt.QtGui import QColor, QIcon, QFont
from qgis.PyQt.QtWidgets import (
    QDialog, QVBoxLayout, QHBoxLayout,
    QPushButton, QLabel, QLineEdit, QFileDialog,
    QMessageBox, QGroupBox
)
from qgis.core import (
    Qgis, QgsProject, QgsWkbTypes, QgsCoordinateTransform,
    QgsVectorLayer, QgsPointXY, QgsRectangle,
    QgsFeatureRequest, QgsFeature, QgsGeometry,
    QgsSingleSymbolRenderer, QgsMarkerSymbol,
    QgsTextFormat, QgsPalLayerSettings, QgsVectorLayerSimpleLabeling,
    QgsTextBufferSettings
)
from qgis.gui import QgsMapTool, QgsRubberBand

# Qt6 では QAction が QtGui に移動
try:
    from qgis.PyQt.QtGui import QAction
except ImportError:
    from qgis.PyQt.QtWidgets import QAction

# ── QGIS 3.x / 4.x enum 互換 ────────────────────────────────────────────────
try:  # QGIS 3.30+ / 4.x
    GEOM_POLYGON = Qgis.GeometryType.Polygon
except AttributeError:  # 旧 QGIS 3.x
    GEOM_POLYGON = QgsWkbTypes.PolygonGeometry

try:
    WKB_POLYGON = Qgis.WkbType.Polygon
    WKB_MULTIPOLYGON = Qgis.WkbType.MultiPolygon
except AttributeError:
    WKB_POLYGON = QgsWkbTypes.Polygon
    WKB_MULTIPOLYGON = QgsWkbTypes.MultiPolygon

try:  # QGIS 3.28+ / 4.x
    SEL_SET = Qgis.SelectBehavior.SetSelection
    SEL_ADD = Qgis.SelectBehavior.AddToSelection
except AttributeError:
    SEL_SET = QgsVectorLayer.SetSelection
    SEL_ADD = QgsVectorLayer.AddToSelection



# ═══════════════════════════════════════════════════════════════════════════════
#  Map Tool  ─ クリック（単体）＋ドラッグ（矩形）選択
# ═══════════════════════════════════════════════════════════════════════════════

class FudeSelectTool(QgsMapTool):
    """
    クリック: 単体選択 / 解除（Shift で追加・切替）
    ドラッグ: 矩形選択（Shift で追加）
    """
    selectionUpdated = pyqtSignal(int)
    DRAG_THRESHOLD_PX = 5

    def __init__(self, canvas, get_layer_fn):
        super().__init__(canvas)
        self._get_layer = get_layer_fn

        self._rb = QgsRubberBand(canvas, GEOM_POLYGON)
        self._rb.setColor(QColor(0, 120, 215, 55))
        self._rb.setStrokeColor(QColor(0, 120, 215, 220))
        self._rb.setWidth(1)

        self._press_pos = None
        self._map_press = None
        self._dragging = False

    def canvasPressEvent(self, e):
        if e.button() == Qt.MouseButton.LeftButton:
            self._press_pos = e.pos()
            self._map_press = self.toMapCoordinates(e.pos())
            self._dragging = False

    def canvasMoveEvent(self, e):
        if self._press_pos is None:
            return
        if (e.pos() - self._press_pos).manhattanLength() > self.DRAG_THRESHOLD_PX:
            self._dragging = True
            end = self.toMapCoordinates(e.pos())
            p = self._map_press
            self._rb.reset(GEOM_POLYGON)
            self._rb.addPoint(QgsPointXY(p.x(), p.y()), False)
            self._rb.addPoint(QgsPointXY(p.x(), end.y()), False)
            self._rb.addPoint(QgsPointXY(end.x(), end.y()), False)
            self._rb.addPoint(QgsPointXY(end.x(), p.y()), True)

    def canvasReleaseEvent(self, e):
        if e.button() != Qt.MouseButton.LeftButton or self._press_pos is None:
            return

        layer = self._get_layer()
        if not layer:
            self._reset()
            return

        add = bool(e.modifiers() & Qt.KeyboardModifier.ShiftModifier)
        map_crs = QgsProject.instance().crs()
        layer_crs = layer.crs()

        if self._dragging:
            end = self.toMapCoordinates(e.pos())
            rect = QgsRectangle(self._map_press, end)
            if map_crs != layer_crs:
                xf = QgsCoordinateTransform(map_crs, layer_crs, QgsProject.instance())
                rect = xf.transformBoundingBox(rect)
            beh = SEL_ADD if add else SEL_SET
            layer.selectByRect(rect, beh)
        else:
            tol = self.canvas().mapUnitsPerPixel() * 6
            pt = self._map_press
            click_rect = QgsRectangle(pt.x() - tol, pt.y() - tol,
                                      pt.x() + tol, pt.y() + tol)
            if map_crs != layer_crs:
                xf = QgsCoordinateTransform(map_crs, layer_crs, QgsProject.instance())
                click_rect = xf.transformBoundingBox(click_rect)

            req = QgsFeatureRequest().setFilterRect(click_rect)
            hit_ids = [f.id() for f in layer.getFeatures(req)]

            if hit_ids:
                if add:
                    existing = set(layer.selectedFeatureIds())
                    if set(hit_ids).issubset(existing):
                        layer.deselect(hit_ids)
                    else:
                        layer.select(hit_ids)
                else:
                    layer.selectByIds(hit_ids)
            elif not add:
                layer.removeSelection()

        self._reset()
        self.selectionUpdated.emit(layer.selectedFeatureCount())

    def _reset(self):
        self._press_pos = None
        self._map_press = None
        self._dragging = False
        self._rb.reset(GEOM_POLYGON)

    def deactivate(self):
        self._rb.reset(GEOM_POLYGON)
        super().deactivate()


# ═══════════════════════════════════════════════════════════════════════════════
#  Geometry helpers  ─ 頂点抽出・並び替え
# ═══════════════════════════════════════════════════════════════════════════════

def _signed_area(pts):
    """Shoelace 公式。正=CCW、負=CW（Y軸上向き座標系）。"""
    n = len(pts)
    a = 0.0
    for i in range(n):
        j = (i + 1) % n
        a += pts[i].x() * pts[j].y() - pts[j].x() * pts[i].y()
    return a / 2.0


def _ensure_clockwise(pts):
    """頂点リストを時計回り (CW) に正規化する。"""
    return pts if _signed_area(pts) < 0 else pts[::-1]


def _ne_start_index(pts):
    """
    平面直角座標系の「北東始点」インデックスを返す。
      survey X = northing = QGIS y 値
      survey Y = easting  = QGIS x 値
    条件: QGIS x 最大 かつ y 最大（BBox 北東隅に最近接）
    """
    max_gx = max(v.x() for v in pts)
    max_gy = max(v.y() for v in pts)
    return min(
        range(len(pts)),
        key=lambda i: math.hypot(pts[i].x() - max_gx, pts[i].y() - max_gy)
    )


def extract_rings(geom):
    """
    ジオメトリから外周リング頂点リスト（重複終点除外）を返す。
    Polygon → 1件、MultiPolygon → 複数件。
    """
    flat = QgsWkbTypes.flatType(geom.wkbType())
    raw_rings = []

    if flat == WKB_POLYGON:
        poly = geom.asPolygon()
        if poly:
            raw_rings.append(poly[0])
    elif flat == WKB_MULTIPOLYGON:
        for poly in geom.asMultiPolygon():
            if poly:
                raw_rings.append(poly[0])

    result = []
    for ring in raw_rings:
        pts = [QgsPointXY(p.x(), p.y()) for p in ring]
        if len(pts) > 1 and pts[0].x() == pts[-1].x() and pts[0].y() == pts[-1].y():
            pts = pts[:-1]
        if len(pts) >= 3:
            result.append(pts)
    return result


def build_vertex_data(feature, layer, project_crs):
    """
    1 地物分の頂点データを生成する。

    Returns list of dict:
      name      : 点名
      survey_x  : 測量X=northing (float)
      survey_y  : 測量Y=easting  (float)
      map_x     : プロジェクトCRS x（ポイントレイヤ表示用）
      map_y     : プロジェクトCRS y（ポイントレイヤ表示用）
    """
    field_names = [f.name() for f in layer.fields()]
    uuid_val = (str(feature['polygon_uuid'])
                if 'polygon_uuid' in field_names else str(feature.id()))
    prefix = uuid_val[:3].ljust(3, '0')

    xform = QgsCoordinateTransform(layer.crs(), project_crs, QgsProject.instance())
    geom = feature.geometry()
    geom.transform(xform)

    records = []
    counter = 1

    for ring_pts in extract_rings(geom):
        ring_pts = _ensure_clockwise(ring_pts)
        idx = _ne_start_index(ring_pts)
        ring_pts = ring_pts[idx:] + ring_pts[:idx]
        for pt in ring_pts:
            records.append({
                'name':     f"{prefix}_{counter:03d}",
                'survey_x': pt.y(),   # northing
                'survey_y': pt.x(),   # easting
                'map_x':    pt.x(),
                'map_y':    pt.y(),
            })
            counter += 1

    return records



def _overpoint_placement():
    """QGIS のバージョンに応じた LabelPlacement.OverPoint を返す。"""
    candidates = (
        getattr(getattr(Qgis, 'LabelPlacement', None), 'OverPoint', None),        # 3.26+ / 4.x
        getattr(getattr(QgsPalLayerSettings, 'Placement', None), 'OverPoint', None),  # 旧 3.x
    )
    return next((c for c in candidates if c is not None), 1)


def _safe_disconnect(signal, slot):
    """未接続・削除済みオブジェクトによる例外を無視してシグナルを切断する。"""
    with contextlib.suppress(TypeError, RuntimeError):
        signal.disconnect(slot)


# ═══════════════════════════════════════════════════════════════════════════════
#  Point layer builder
# ═══════════════════════════════════════════════════════════════════════════════

def create_point_layer(all_records, project_crs, layer_name):
    """
    頂点レコードリストからメモリポイントレイヤを作成してプロジェクトに追加する。
    シンボル: オレンジ丸  ラベル: 点名
    """
    crs_str = project_crs.authid() if project_crs.isValid() else "EPSG:4326"
    mem_layer = QgsVectorLayer(
        f"Point?crs={crs_str}"
        f"&field=点名:string(40)"
        f"&field=X座標:double"
        f"&field=Y座標:double",
        layer_name,
        "memory"
    )

    provider = mem_layer.dataProvider()
    features = []
    for rec in all_records:
        feat = QgsFeature()
        feat.setGeometry(QgsGeometry.fromPointXY(QgsPointXY(rec['map_x'], rec['map_y'])))
        feat.setAttributes([rec['name'], rec['survey_x'], rec['survey_y']])
        features.append(feat)
    provider.addFeatures(features)
    mem_layer.updateExtents()

    # ── シンボル（オレンジ丸）──────────────────────────────────────────────
    symbol = QgsMarkerSymbol.createSimple({
        'name':          'circle',
        'color':         '230,100,30,220',
        'outline_color': '160,55,10,255',
        'outline_width': '0.35',
        'size':          '2.8',
        'size_unit':     'MM',
    })
    mem_layer.setRenderer(QgsSingleSymbolRenderer(symbol))

    # ── ラベル（点名、白背景バッファ付き）────────────────────────────────
    lbl = QgsPalLayerSettings()
    lbl.fieldName = '点名'
    lbl.enabled = True
    lbl.placement = _overpoint_placement()

    txt_fmt = QgsTextFormat()
    txt_fmt.setFont(QFont("Arial", 7))
    txt_fmt.setSize(7)
    txt_fmt.setColor(QColor(40, 40, 40, 255))

    buf = QgsTextBufferSettings()
    buf.setEnabled(True)
    buf.setSize(0.8)
    buf.setColor(QColor(255, 255, 255, 210))
    txt_fmt.setBuffer(buf)

    lbl.setFormat(txt_fmt)
    mem_layer.setLabeling(QgsVectorLayerSimpleLabeling(lbl))
    mem_layer.setLabelsEnabled(True)

    QgsProject.instance().addMapLayer(mem_layer)
    return mem_layer


# ═══════════════════════════════════════════════════════════════════════════════
#  Dialog
# ═══════════════════════════════════════════════════════════════════════════════

class FudeExportDialog(QDialog):
    def __init__(self, iface, parent=None):
        super().__init__(parent)
        self.iface = iface
        self.canvas = iface.mapCanvas()

        self._target_layer = None       # 読み込んだ筆ポリゴンレイヤ
        self._select_tool = None
        self._prev_tool = None
        self._connected_layer = None

        self.setWindowTitle("筆ポリゴン 頂点座標 CSV エクスポート")
        self.setWindowFlags(self.windowFlags() | Qt.WindowType.WindowStaysOnTopHint)
        self.setMinimumWidth(460)
        self._build_ui()

    # ── UI 構築 ─────────────────────────────────────────────────────────────

    def _build_ui(self):
        root = QVBoxLayout(self)
        root.setSpacing(10)
        root.setContentsMargins(12, 12, 12, 12)

        # ── ① GeoJSON 読み込み ──────────────────────────────────────────────
        g0 = QGroupBox("① GeoJSON ファイルの読み込み")
        v0 = QVBoxLayout(g0)

        h0a = QHBoxLayout()
        self.edit_geojson = QLineEdit()
        self.edit_geojson.setPlaceholderText("GeoJSON ファイルを選択してください...")
        self.edit_geojson.setReadOnly(True)
        btn_geojson = QPushButton("参照")
        btn_geojson.setFixedWidth(54)
        btn_geojson.clicked.connect(self._browse_geojson)
        h0a.addWidget(self.edit_geojson)
        h0a.addWidget(btn_geojson)
        v0.addLayout(h0a)

        h0b = QHBoxLayout()
        self.btn_load = QPushButton("レイヤとして読み込む")
        self.btn_load.setMinimumHeight(28)
        self.btn_load.clicked.connect(self._load_geojson)
        self.lbl_loaded = QLabel("")
        self.lbl_loaded.setStyleSheet("color: #107c10; font-size: 11px;")
        h0b.addWidget(self.btn_load)
        h0b.addWidget(self.lbl_loaded)
        h0b.addStretch()
        v0.addLayout(h0b)
        root.addWidget(g0)

        # ── ② 地物選択 ──────────────────────────────────────────────────────
        g2 = QGroupBox("② 地物選択")
        v2 = QVBoxLayout(g2)

        note = QLabel("クリック: 単体選択 ／ ドラッグ: 矩形選択（Shift で追加・切替）")
        note.setStyleSheet("color: gray; font-size: 11px;")
        v2.addWidget(note)

        h2 = QHBoxLayout()
        self.btn_sel = QPushButton("▶  選択ツール  ON")
        self.btn_sel.setCheckable(True)
        self.btn_sel.setMinimumHeight(30)
        self.btn_sel.clicked.connect(self._toggle_select_tool)
        self.btn_clear = QPushButton("選択解除")
        self.btn_clear.setMinimumHeight(30)
        self.btn_clear.setFixedWidth(80)
        self.btn_clear.clicked.connect(self._clear_selection)
        h2.addWidget(self.btn_sel)
        h2.addWidget(self.btn_clear)
        v2.addLayout(h2)

        self.lbl_count = QLabel("選択中: 0 件")
        self.lbl_count.setStyleSheet("font-weight: bold;")
        v2.addWidget(self.lbl_count)
        root.addWidget(g2)

        # ── ③ 出力 CSV ──────────────────────────────────────────────────────
        g3 = QGroupBox("③ 出力 CSV ファイル")
        h3 = QHBoxLayout(g3)
        self.edit_path = QLineEdit()
        self.edit_path.setPlaceholderText("保存先のファイルパスを指定してください...")
        btn_browse = QPushButton("参照")
        btn_browse.setFixedWidth(54)
        btn_browse.clicked.connect(self._browse_csv)
        h3.addWidget(self.edit_path)
        h3.addWidget(btn_browse)
        root.addWidget(g3)

        # ── 実行ボタン ───────────────────────────────────────────────────────
        h_btn = QHBoxLayout()
        self.btn_export = QPushButton("エクスポート")
        self.btn_export.setDefault(True)
        self.btn_export.setMinimumHeight(32)
        self.btn_export.setMinimumWidth(130)
        self.btn_export.setStyleSheet(
            "QPushButton { background-color: #0078d4; color: white; "
            "border-radius: 4px; font-weight: bold; }"
            "QPushButton:hover { background-color: #106ebe; }"
            "QPushButton:pressed { background-color: #005a9e; }"
        )
        btn_close = QPushButton("閉じる")
        btn_close.setMinimumHeight(32)
        self.btn_export.clicked.connect(self._do_export)
        btn_close.clicked.connect(self.close)
        h_btn.addStretch()
        h_btn.addWidget(self.btn_export)
        h_btn.addWidget(btn_close)
        root.addLayout(h_btn)

    # ── GeoJSON 読み込み ─────────────────────────────────────────────────────

    def _browse_geojson(self):
        path, _ = QFileDialog.getOpenFileName(
            self, "GeoJSON ファイルを選択", "",
            "GeoJSON ファイル (*.geojson *.json);;すべてのファイル (*)"
        )
        if path:
            self.edit_geojson.setText(path)
            self.lbl_loaded.setText("")

    def _load_geojson(self):
        path = self.edit_geojson.text().strip()
        if not path:
            QMessageBox.warning(self, "警告", "GeoJSON ファイルを選択してください。")
            return

        layer_name = os.path.splitext(os.path.basename(path))[0]

        # 同一ソースが既に読み込まれている場合
        existing = [
            lyr for lyr in QgsProject.instance().mapLayers().values()
            if isinstance(lyr, QgsVectorLayer) and lyr.source() == path
        ]
        if existing:
            ret = QMessageBox.question(
                self, "確認",
                f"「{layer_name}」は既に読み込まれています。\n再度読み込みますか？",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No
            )
            if ret == QMessageBox.StandardButton.No:
                self._set_target_layer(existing[0])
                self.lbl_loaded.setText(
                    f"✔ 既存レイヤを使用（{existing[0].featureCount():,} 件）")
                return

        layer = QgsVectorLayer(path, layer_name, "ogr")
        if not layer.isValid():
            QMessageBox.critical(
                self, "読み込みエラー",
                f"GeoJSON の読み込みに失敗しました。\n{path}"
            )
            return

        if layer.geometryType() != GEOM_POLYGON:
            QMessageBox.warning(
                self, "警告",
                "読み込んだファイルにポリゴン地物が含まれていません。\n"
                "農水省筆ポリゴンの GeoJSON ファイルを指定してください。"
            )
            return

        QgsProject.instance().addMapLayer(layer)

        # マップをレイヤ範囲にズーム
        extent = layer.extent()
        if layer.crs() != QgsProject.instance().crs() and \
                QgsProject.instance().crs().isValid():
            xf = QgsCoordinateTransform(
                layer.crs(), QgsProject.instance().crs(), QgsProject.instance())
            extent = xf.transformBoundingBox(extent)
        self.canvas.setExtent(extent)
        self.canvas.refresh()

        self._set_target_layer(layer)
        self.lbl_loaded.setText(f"✔ 読み込み完了（{layer.featureCount():,} 件）")

    # ── レイヤ管理（内部）────────────────────────────────────────────────────

    def _set_target_layer(self, layer):
        """対象レイヤを切り替え、selectionChanged シグナルを繋ぎ直す。"""
        if self._connected_layer:
            _safe_disconnect(self._connected_layer.selectionChanged, self._update_count)
        self._target_layer = layer
        self._connected_layer = layer
        if layer:
            layer.selectionChanged.connect(self._update_count)
            self.iface.setActiveLayer(layer)
        self._update_count()

    def _update_count(self, *_):
        n = self._target_layer.selectedFeatureCount() if self._target_layer else 0
        self.lbl_count.setText(f"選択中: {n} 件")

    # ── 選択ツール ───────────────────────────────────────────────────────────

    def _toggle_select_tool(self):
        if self.btn_sel.isChecked():
            self._activate_select_tool()
        else:
            self._deactivate_select_tool()

    def _activate_select_tool(self):
        if not self._target_layer:
            self.btn_sel.setChecked(False)
            QMessageBox.warning(
                self, "警告",
                "先に「① GeoJSON ファイルの読み込み」でレイヤを読み込んでください。"
            )
            return
        self.iface.setActiveLayer(self._target_layer)
        self._prev_tool = self.canvas.mapTool()
        self._select_tool = FudeSelectTool(self.canvas, lambda: self._target_layer)
        self._select_tool.selectionUpdated.connect(
            lambda n: self.lbl_count.setText(f"選択中: {n} 件"))
        self._select_tool.deactivated.connect(self._on_tool_externally_deactivated)
        self.canvas.setMapTool(self._select_tool)
        self.btn_sel.setText("■  選択ツール  OFF")

    def _deactivate_select_tool(self, restore_canvas=True):
        if self._select_tool:
            _safe_disconnect(self._select_tool.deactivated,
                             self._on_tool_externally_deactivated)
            self._select_tool = None
        if restore_canvas:
            if self._prev_tool:
                self.canvas.setMapTool(self._prev_tool)
            else:
                self.iface.actionPan().trigger()
        self._prev_tool = None
        self.btn_sel.setChecked(False)
        self.btn_sel.setText("▶  選択ツール  ON")

    def _on_tool_externally_deactivated(self):
        self._select_tool = None
        self._prev_tool = None
        self.btn_sel.setChecked(False)
        self.btn_sel.setText("▶  選択ツール  ON")

    def _clear_selection(self):
        if self._target_layer:
            self._target_layer.removeSelection()

    # ── 出力パス ─────────────────────────────────────────────────────────────

    def _browse_csv(self):
        path, _ = QFileDialog.getSaveFileName(
            self, "出力 CSV ファイルを指定", "",
            "CSV ファイル (*.csv);;すべてのファイル (*)"
        )
        if path:
            if not path.lower().endswith('.csv'):
                path += '.csv'
            self.edit_path.setText(path)

    # ── エクスポート ─────────────────────────────────────────────────────────

    def _do_export(self):
        if not self._target_layer:
            QMessageBox.warning(
                self, "エラー",
                "レイヤが読み込まれていません。\n"
                "「① GeoJSON ファイルの読み込み」を先に実行してください。"
            )
            return

        features = list(self._target_layer.selectedFeatures())
        if not features:
            QMessageBox.warning(
                self, "エラー",
                "地物が選択されていません。\n"
                "「選択ツール ON」でマップ上の地物を選択してからエクスポートしてください。"
            )
            return

        out_path = self.edit_path.text().strip()
        if not out_path:
            QMessageBox.warning(self, "エラー", "出力 CSV ファイルを指定してください。")
            return

        project_crs = QgsProject.instance().crs()
        if not project_crs.isValid():
            QMessageBox.warning(
                self, "警告",
                "プロジェクトの CRS が設定されていません。\n"
                "プロジェクトプロパティで平面直角座標系（例: EPSG:6677 等）を"
                "設定してください。"
            )
            return

        try:
            all_records = []
            skipped = 0
            for feat in features:
                try:
                    recs = build_vertex_data(feat, self._target_layer, project_crs)
                    all_records.extend(recs)
                except Exception:
                    skipped += 1

            if not all_records:
                QMessageBox.warning(
                    self, "警告",
                    "出力できる頂点がありませんでした。\n"
                    "選択地物のジオメトリを確認してください。"
                )
                return

            # ── CSV 書き出し ─────────────────────────────────────────────
            with open(out_path, 'w', newline='', encoding='utf-8-sig') as f:
                writer = csv.writer(f)
                writer.writerow(['点名', 'X座標', 'Y座標'])
                for rec in all_records:
                    writer.writerow([
                        rec['name'],
                        f"{rec['survey_x']:.3f}",
                        f"{rec['survey_y']:.3f}",
                    ])

            # ── ポイントレイヤ作成・追加 ──────────────────────────────────
            csv_basename = os.path.splitext(os.path.basename(out_path))[0]
            pt_layer_name = f"{csv_basename}_点"
            create_point_layer(all_records, project_crs, pt_layer_name)

            msg = (
                f"エクスポート完了\n\n"
                f"地物数 : {len(features) - skipped} 件\n"
                f"点数   : {len(all_records)} 点\n\n"
                f"CSV    : {out_path}\n"
                f"レイヤ : {pt_layer_name}"
            )
            if skipped:
                msg += f"\n\n※ {skipped} 件の地物はスキップされました。"
            QMessageBox.information(self, "完了", msg)

        except PermissionError:
            QMessageBox.critical(
                self, "書き込みエラー",
                "ファイルへの書き込みに失敗しました。\n"
                "ファイルが他のアプリケーションで開かれていないか確認してください。"
            )
        except Exception as ex:
            QgsProject.instance()  # keep reference
            QMessageBox.critical(
                self, "エラー",
                f"エクスポート中に予期しないエラーが発生しました:\n{ex}"
            )

    # ── ウィンドウクローズ ────────────────────────────────────────────────────

    def closeEvent(self, e):
        self._deactivate_select_tool(restore_canvas=True)
        if self._connected_layer:
            _safe_disconnect(self._connected_layer.selectionChanged, self._update_count)
        super().closeEvent(e)


# ═══════════════════════════════════════════════════════════════════════════════
#  Plugin entry point
# ═══════════════════════════════════════════════════════════════════════════════

class FudePolygonExporter:
    def __init__(self, iface):
        self.iface = iface
        self.action = None
        self.dialog = None

    def initGui(self):
        icon_path = os.path.join(os.path.dirname(__file__), 'icon.svg')
        icon = QIcon(icon_path) if os.path.exists(icon_path) else QIcon()

        self.action = QAction(icon, "筆ポリゴン CSVエクスポート",
                              self.iface.mainWindow())
        self.action.setStatusTip(
            "農水省筆ポリゴンの頂点座標を平面直角座標系で CSV エクスポート"
        )
        self.action.triggered.connect(self.run)
        self.iface.addToolBarIcon(self.action)
        self.iface.addPluginToVectorMenu("筆ポリゴン CSVエクスポート", self.action)

    def unload(self):
        self.iface.removeToolBarIcon(self.action)
        self.iface.removePluginVectorMenu("筆ポリゴン CSVエクスポート", self.action)
        if self.dialog and self.dialog.isVisible():
            self.dialog.close()
        del self.action

    def run(self):
        if self.dialog is None or not self.dialog.isVisible():
            self.dialog = FudeExportDialog(self.iface, self.iface.mainWindow())
        self.dialog.show()
        self.dialog.raise_()
        self.dialog.activateWindow()

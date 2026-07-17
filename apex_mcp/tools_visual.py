"""Visual region tools ported from external apex-mcp (MIT).

Six region types that render charts or rich data cards:
``add_jet_chart``, ``add_gauge``, ``add_funnel``, ``add_sparkline``,
``add_metric_cards``, ``add_calendar``.

All go through the ``protocol_write`` gate via their server-level registrations.
The color-name palette from the external repo's ``palette.py`` is inlined here
as a simple dict — we don't support the full palette API yet, but callers can
pass a hex string directly and it falls through.
"""
from __future__ import annotations

from typing import Any, Optional

from .db import db_apex
from .ids import ids
from .session import session, RegionInfo, ChartInfo
from .templates import REGION_TMPL_STANDARD, REGION_TMPL_BLANK
from .utils import _esc, _blk, _sql_to_varchar2
from .validators import validate_chart_type


COLORS = {
    "blue":   "#1e88e5",
    "green":  "#43a047",
    "orange": "#fb8c00",
    "red":    "#e53935",
    "purple": "#8e24aa",
    "teal":   "#00897b",
    "indigo": "#3949ab",
    "amber":  "#ffb300",
    "grey":   "#757575",
    "pink":   "#d81b60",
}


def _resolve_color(name_or_hex: str) -> str:
    """Return a hex color from a named key or pass-through if already hex-like."""
    if not name_or_hex:
        return "#757575"
    if name_or_hex.startswith("#"):
        return name_or_hex
    return COLORS.get(name_or_hex.lower(), "#757575")


# ── JET chart ────────────────────────────────────────────────────────────────

def add_jet_chart(
    page_id: int,
    region_name: str,
    chart_type: str = "bar",
    sql_query: str = "",
    label_column: str = "LABEL",
    value_column: str = "VALUE",
    series_name: str = "",
    height: int = 400,
    y_axis_title: str = "",
    x_axis_title: str = "",
    legend_position: str = "end",
    orientation: str = "vertical",
    sequence: int = 20,
    extra_series: Optional[list[dict[str, Any]]] = None,
) -> dict:
    """Add an Oracle JET chart region.

    chart_type: bar | bar_horizontal | line | area | pie | donut | combo.
    """
    try:
        validate_chart_type(chart_type)
    except ValueError as e:
        return {"ok": False, "error": str(e)}
    if not session.import_begun:
        return {"ok": False, "error": "No import session. Call create_app first."}
    if page_id not in session.pages:
        return {"ok": False, "error": f"Page {page_id} not in session."}
    if not sql_query.strip():
        return {"ok": False, "error": "sql_query is required."}

    chart_type_lower = chart_type.lower()
    apex_chart_type = {
        "bar": "bar", "bar_horizontal": "bar", "line": "line",
        "area": "area", "pie": "pie", "donut": "donut", "combo": "combo",
    }.get(chart_type_lower, "bar")
    is_pie_type = apex_chart_type in ("pie", "donut")
    apex_orientation = "horizontal" if chart_type_lower == "bar_horizontal" else orientation
    effective_series_name = series_name or region_name
    stack_val = "on" if apex_chart_type == "area" else "off"
    pie_params = (
        ",p_pie_other_threshold=>0\n,p_pie_selection_effect=>'highlightAndExplode'"
        if is_pie_type else ""
    )

    region_id = ids.next(f"chart_region_{page_id}_{_esc(region_name)}")
    chart_id = ids.next(f"chart_{page_id}_{_esc(region_name)}")
    series_id = ids.next(f"chart_series_{page_id}_{_esc(region_name)}_1")

    try:
        db_apex.plsql(_blk(f"""
wwv_flow_imp_page.create_page_plug(
 p_id=>wwv_flow_imp.id({region_id})

 ,p_flow_id=>wwv_flow.g_flow_id
 ,p_page_id=>{page_id}
,p_plug_name=>'{_esc(region_name)}'
,p_region_template_options=>'#DEFAULT#:t-Region--scrollBody'
,p_escape_on_http_output=>'Y'
,p_plug_template=>{REGION_TMPL_STANDARD}
,p_plug_display_sequence=>{sequence}
,p_plug_display_point=>'BODY'
,p_plug_source_type=>'NATIVE_JET_CHART'
,p_plug_query_num_rows=>15
);"""))

        db_apex.plsql(_blk(f"""
wwv_flow_imp_page.create_jet_chart(
 p_id=>wwv_flow_imp.id({chart_id})

 ,p_flow_id=>wwv_flow.g_flow_id
 ,p_page_id=>{page_id}
,p_region_id=>wwv_flow_imp.id({region_id})
,p_chart_type=>'{apex_chart_type}'
,p_height=>'{height}'
,p_animation_on_display=>'auto'
,p_animation_on_data_change=>'auto'
,p_orientation=>'{apex_orientation}'
,p_stack=>'{stack_val}'
,p_connect_nulls=>'Y'
,p_sorting=>'label-asc'
,p_fill_multi_series_gaps=>true
,p_tooltip_rendered=>'Y'
,p_show_series_name=>true
,p_show_group_name=>true
,p_show_value=>true
,p_show_label=>true
,p_legend_rendered=>'on'
,p_legend_position=>'{legend_position}'
,p_overview_rendered=>'off'
{pie_params}
,p_horizontal_grid=>'auto'
,p_vertical_grid=>'auto'
);"""))

        pie_label_params = (
            "\n,p_items_label_rendered=>true"
            "\n,p_items_label_position=>'auto'"
            "\n,p_items_label_display_as=>'LABEL'"
            if is_pie_type else
            "\n,p_items_label_rendered=>false"
            "\n,p_items_label_display_as=>'PERCENT'"
        )
        db_apex.plsql(_blk(f"""
wwv_flow_imp_page.create_jet_chart_series(
 p_id=>wwv_flow_imp.id({series_id})

 ,p_flow_id=>wwv_flow.g_flow_id
 ,p_page_id=>{page_id}
,p_chart_id=>wwv_flow_imp.id({chart_id})
,p_seq=>10
,p_name=>'{_esc(effective_series_name)}'
,p_data_source_type=>'SQL'
,p_data_source=>{_sql_to_varchar2(sql_query)}
,p_items_value_column_name=>'{_esc(value_column.upper())}'
,p_items_label_column_name=>'{_esc(label_column.upper())}'
,p_assigned_to_y2=>'off'
{pie_label_params}
,p_threshold_display=>'onIndicator'
);"""))

        for i, s in enumerate(extra_series or [], start=2):
            ex_series_id = ids.next(f"chart_series_{page_id}_{_esc(region_name)}_{i}")
            db_apex.plsql(_blk(f"""
wwv_flow_imp_page.create_jet_chart_series(
 p_id=>wwv_flow_imp.id({ex_series_id})

 ,p_flow_id=>wwv_flow.g_flow_id
 ,p_page_id=>{page_id}
,p_chart_id=>wwv_flow_imp.id({chart_id})
,p_seq=>{i * 10}
,p_name=>'{_esc(s.get("series_name", f"Series {i}"))}'
,p_data_source_type=>'SQL'
,p_data_source=>{_sql_to_varchar2(s.get("sql", sql_query))}
,p_items_value_column_name=>'{_esc(s.get("value_column", "VALUE").upper())}'
,p_items_label_column_name=>'{_esc(s.get("label_column", label_column).upper())}'
,p_assigned_to_y2=>'off'
,p_items_label_rendered=>false
,p_items_label_display_as=>'PERCENT'
,p_threshold_display=>'onIndicator'
);"""))

        if not is_pie_type:
            y_axis_id = ids.next(f"chart_y_{page_id}_{_esc(region_name)}")
            x_axis_id = ids.next(f"chart_x_{page_id}_{_esc(region_name)}")
            y_title_line = f",p_title=>'{_esc(y_axis_title)}'" if y_axis_title else ""
            x_title_line = f",p_title=>'{_esc(x_axis_title)}'" if x_axis_title else ""
            db_apex.plsql(_blk(f"""
wwv_flow_imp_page.create_jet_chart_axis(
 p_id=>wwv_flow_imp.id({y_axis_id})

 ,p_flow_id=>wwv_flow.g_flow_id
 ,p_page_id=>{page_id}
,p_chart_id=>wwv_flow_imp.id({chart_id})
,p_axis=>'y'
,p_is_rendered=>'on'
{y_title_line}
,p_scaling=>'linear'
,p_baseline_scaling=>'zero'
,p_major_tick_rendered=>'on'
,p_tick_label_rendered=>'on'
);"""))
            db_apex.plsql(_blk(f"""
wwv_flow_imp_page.create_jet_chart_axis(
 p_id=>wwv_flow_imp.id({x_axis_id})

 ,p_flow_id=>wwv_flow.g_flow_id
 ,p_page_id=>{page_id}
,p_chart_id=>wwv_flow_imp.id({chart_id})
,p_axis=>'x'
,p_is_rendered=>'on'
{x_title_line}
,p_scaling=>'linear'
,p_baseline_scaling=>'zero'
,p_major_tick_rendered=>'on'
,p_tick_label_rendered=>'on'
,p_tick_label_position=>'outside'
);"""))

        session.regions[region_id] = RegionInfo(
            region_id=region_id, page_id=page_id,
            region_name=region_name, region_type="chart",
        )
        session.charts[region_id] = ChartInfo(
            region_id=region_id, page_id=page_id,
            region_name=region_name, chart_type=apex_chart_type,
        )
        session.track_component("region", region_id)
        return {
            "ok": True,
            "region_id": region_id,
            "chart_id": chart_id,
            "chart_type": apex_chart_type,
            "series_count": 1 + len(extra_series or []),
            "page_id": page_id,
        }
    except Exception as e:
        return {"ok": False, "error": str(e)}


# ── Gauge ────────────────────────────────────────────────────────────────────

def add_gauge(
    page_id: int,
    region_name: str,
    sql_query: str,
    value_column: str = "VALUE",
    min_value: float = 0,
    max_value: float = 100,
    height: int = 300,
    sequence: int = 20,
) -> dict:
    """Add a circular dial gauge for a single numeric KPI."""
    if not session.import_begun:
        return {"ok": False, "error": "No import session. Call create_app first."}
    if page_id not in session.pages:
        return {"ok": False, "error": f"Page {page_id} not in session."}
    if not sql_query.strip():
        return {"ok": False, "error": "sql_query is required."}

    region_id = ids.next(f"gauge_region_{page_id}_{_esc(region_name)}")
    chart_id = ids.next(f"gauge_chart_{page_id}_{_esc(region_name)}")
    series_id = ids.next(f"gauge_series_{page_id}_{_esc(region_name)}")

    try:
        db_apex.plsql(_blk(f"""
wwv_flow_imp_page.create_page_plug(
 p_id=>wwv_flow_imp.id({region_id})

 ,p_flow_id=>wwv_flow.g_flow_id
 ,p_page_id=>{page_id}
,p_plug_name=>'{_esc(region_name)}'
,p_region_template_options=>'#DEFAULT#:t-Region--scrollBody'
,p_plug_template=>{REGION_TMPL_STANDARD}
,p_plug_display_sequence=>{sequence}
,p_plug_display_point=>'BODY'
,p_plug_source_type=>'NATIVE_JET_CHART'
,p_plug_query_num_rows=>15
);"""))
        db_apex.plsql(_blk(f"""
wwv_flow_imp_page.create_jet_chart(
 p_id=>wwv_flow_imp.id({chart_id})

 ,p_flow_id=>wwv_flow.g_flow_id
 ,p_page_id=>{page_id}
,p_region_id=>wwv_flow_imp.id({region_id})
,p_chart_type=>'dial'
,p_height=>'{height}'
,p_animation_on_display=>'auto'
,p_gauge_orientation=>'circular'
,p_gauge_plot_area=>'on'
,p_show_gauge_value=>true
,p_legend_rendered=>'off'
,p_overview_rendered=>'off'
);"""))
        db_apex.plsql(_blk(f"""
wwv_flow_imp_page.create_jet_chart_series(
 p_id=>wwv_flow_imp.id({series_id})

 ,p_flow_id=>wwv_flow.g_flow_id
 ,p_page_id=>{page_id}
,p_chart_id=>wwv_flow_imp.id({chart_id})
,p_seq=>10
,p_name=>'{_esc(region_name)}'
,p_data_source_type=>'SQL'
,p_data_source=>{_sql_to_varchar2(sql_query)}
,p_items_value_column_name=>'{_esc(value_column.upper())}'
,p_items_label_column_name=>'{_esc(value_column.upper())}'
,p_assigned_to_y2=>'off'
,p_items_label_rendered=>false
,p_items_label_display_as=>'PERCENT'
,p_threshold_display=>'onIndicator'
);"""))
        session.regions[region_id] = RegionInfo(
            region_id=region_id, page_id=page_id,
            region_name=region_name, region_type="gauge",
        )
        session.charts[region_id] = ChartInfo(
            region_id=region_id, page_id=page_id,
            region_name=region_name, chart_type="dial",
        )
        session.track_component("region", region_id)
        return {
            "ok": True,
            "region_id": region_id,
            "chart_id": chart_id,
            "chart_type": "dial",
            "page_id": page_id,
            "min_value": min_value,
            "max_value": max_value,
        }
    except Exception as e:
        return {"ok": False, "error": str(e)}


# ── Funnel ───────────────────────────────────────────────────────────────────

def add_funnel(
    page_id: int,
    region_name: str,
    sql_query: str,
    label_column: str = "LABEL",
    value_column: str = "VALUE",
    series_name: str = "",
    height: int = 380,
    sequence: int = 20,
) -> dict:
    """Add a funnel chart (stages ordered top-to-bottom by the SQL's ORDER BY)."""
    if not session.import_begun:
        return {"ok": False, "error": "No import session. Call create_app first."}
    if page_id not in session.pages:
        return {"ok": False, "error": f"Page {page_id} not in session."}
    if not sql_query.strip():
        return {"ok": False, "error": "sql_query is required."}

    region_id = ids.next(f"funnel_region_{page_id}_{_esc(region_name)}")
    chart_id = ids.next(f"funnel_chart_{page_id}_{_esc(region_name)}")
    series_id = ids.next(f"funnel_series_{page_id}_{_esc(region_name)}")

    try:
        db_apex.plsql(_blk(f"""
wwv_flow_imp_page.create_page_plug(
 p_id=>wwv_flow_imp.id({region_id})

 ,p_flow_id=>wwv_flow.g_flow_id
 ,p_page_id=>{page_id}
,p_plug_name=>'{_esc(region_name)}'
,p_region_template_options=>'#DEFAULT#:t-Region--scrollBody'
,p_plug_template=>{REGION_TMPL_STANDARD}
,p_plug_display_sequence=>{sequence}
,p_plug_display_point=>'BODY'
,p_plug_source_type=>'NATIVE_JET_CHART'
,p_plug_query_num_rows=>15
);"""))
        db_apex.plsql(_blk(f"""
wwv_flow_imp_page.create_jet_chart(
 p_id=>wwv_flow_imp.id({chart_id})

 ,p_flow_id=>wwv_flow.g_flow_id
 ,p_page_id=>{page_id}
,p_region_id=>wwv_flow_imp.id({region_id})
,p_chart_type=>'funnel'
,p_height=>'{height}'
,p_animation_on_display=>'auto'
,p_legend_rendered=>'on'
,p_legend_position=>'end'
,p_tooltip_rendered=>'Y'
,p_show_series_name=>true
,p_show_value=>true
);"""))
        db_apex.plsql(_blk(f"""
wwv_flow_imp_page.create_jet_chart_series(
 p_id=>wwv_flow_imp.id({series_id})

 ,p_flow_id=>wwv_flow.g_flow_id
 ,p_page_id=>{page_id}
,p_chart_id=>wwv_flow_imp.id({chart_id})
,p_seq=>10
,p_name=>'{_esc(series_name or region_name)}'
,p_data_source_type=>'SQL'
,p_data_source=>{_sql_to_varchar2(sql_query)}
,p_items_value_column_name=>'{_esc(value_column.upper())}'
,p_items_label_column_name=>'{_esc(label_column.upper())}'
,p_assigned_to_y2=>'off'
,p_items_label_rendered=>true
,p_items_label_position=>'auto'
,p_items_label_display_as=>'LABEL'
,p_threshold_display=>'onIndicator'
);"""))
        session.regions[region_id] = RegionInfo(
            region_id=region_id, page_id=page_id,
            region_name=region_name, region_type="funnel",
        )
        session.charts[region_id] = ChartInfo(
            region_id=region_id, page_id=page_id,
            region_name=region_name, chart_type="funnel",
        )
        session.track_component("region", region_id)
        return {
            "ok": True,
            "region_id": region_id,
            "chart_id": chart_id,
            "chart_type": "funnel",
            "page_id": page_id,
        }
    except Exception as e:
        return {"ok": False, "error": str(e)}


# ── Calendar ─────────────────────────────────────────────────────────────────

def add_calendar(
    page_id: int,
    region_name: str,
    sql_query: str,
    date_column: str,
    title_column: str,
    end_date_column: Optional[str] = None,
    display_as: str = "month",
    sequence: int = 10,
) -> dict:
    """Add a native CSS calendar region (month/week/day/list view)."""
    if not session.import_begun:
        return {"ok": False, "error": "No import session. Call create_app first."}
    if page_id not in session.pages:
        return {"ok": False, "error": f"Page {page_id} not in session."}
    if not sql_query.strip() or not date_column.strip() or not title_column.strip():
        return {"ok": False, "error": "sql_query, date_column and title_column are required."}
    view = display_as.lower().strip()
    if view not in ("month", "week", "day", "list"):
        return {"ok": False, "error": f"display_as '{display_as}' invalid. Use month|week|day|list."}

    region_id = ids.next(f"cal_region_{page_id}_{_esc(region_name)}")
    end_col = end_date_column.upper() if end_date_column else ""

    try:
        db_apex.plsql(_blk(f"""
wwv_flow_imp_page.create_page_plug(
 p_id=>wwv_flow_imp.id({region_id})

 ,p_flow_id=>wwv_flow.g_flow_id
 ,p_page_id=>{page_id}
,p_plug_name=>'{_esc(region_name)}'
,p_region_template_options=>'#DEFAULT#:t-Region--scrollBody'
,p_plug_template=>{REGION_TMPL_STANDARD}
,p_plug_display_sequence=>{sequence}
,p_plug_display_point=>'BODY'
,p_plug_source_type=>'NATIVE_CSS_CALENDAR'
,p_plug_source=>{_sql_to_varchar2(sql_query)}
,p_attribute_01=>'{_esc(date_column.upper())}'
,p_attribute_02=>'{_esc(title_column.upper())}'
,p_attribute_03=>'{view}'
,p_attribute_04=>'{_esc(end_col)}'
);"""))
        session.regions[region_id] = RegionInfo(
            region_id=region_id, page_id=page_id,
            region_name=region_name, region_type="calendar",
        )
        session.track_component("region", region_id)
        return {
            "ok": True,
            "region_id": region_id,
            "page_id": page_id,
            "display_as": view,
            "date_column": date_column.upper(),
            "title_column": title_column.upper(),
            "end_date_column": end_col or None,
        }
    except Exception as e:
        return {"ok": False, "error": str(e)}


# ── Metric cards ─────────────────────────────────────────────────────────────

def add_metric_cards(
    page_id: int,
    region_name: str,
    metrics: list[dict[str, Any]],
    sequence: int = 10,
    columns: int = 4,
    style: str = "gradient",
) -> dict:
    """Render a row of metric cards with animated counters.

    style: "gradient" | "white" | "dark". Each metric dict supports
    label, sql, icon, color (name or hex), prefix, suffix, subtitle, link_page.
    """
    if not session.import_begun:
        return {"ok": False, "error": "No import session. Call create_app first."}
    if page_id not in session.pages:
        return {"ok": False, "error": f"Page {page_id} not in session."}
    if not metrics:
        return {"ok": False, "error": "At least one metric is required."}

    auto_colors = ["blue", "green", "orange", "red", "purple", "teal", "indigo", "amber"]
    gradient_map = {
        "blue":   ("linear-gradient(135deg,#1e88e5,#1565c0)", "#fff"),
        "green":  ("linear-gradient(135deg,#43a047,#2e7d32)", "#fff"),
        "orange": ("linear-gradient(135deg,#fb8c00,#e65100)", "#fff"),
        "red":    ("linear-gradient(135deg,#e53935,#b71c1c)", "#fff"),
        "purple": ("linear-gradient(135deg,#8e24aa,#6a1b9a)", "#fff"),
        "teal":   ("linear-gradient(135deg,#00897b,#004d40)", "#fff"),
        "indigo": ("linear-gradient(135deg,#3949ab,#1a237e)", "#fff"),
        "amber":  ("linear-gradient(135deg,#ffb300,#ff6f00)", "#fff"),
    }
    dark_map = {
        "blue": "#60a5fa", "green": "#34d399", "orange": "#fb923c",
        "red": "#f87171", "purple": "#c084fc", "teal": "#2dd4bf",
        "indigo": "#818cf8", "amber": "#fbbf24",
    }
    col_pct = {2: "48%", 3: "31%", 4: "23%", 6: "15%"}.get(columns, "23%")
    region_id = ids.next(f"metric_region_{page_id}_{_esc(region_name)}")

    css_base = f"""
  sys.htp.p('<style>
    .apex-metric-grid{{display:flex;flex-wrap:wrap;gap:16px;padding:8px 0;}}
    .apex-metric-card{{flex:1 1 {col_pct};min-width:160px;border-radius:12px;
      padding:20px 18px;cursor:pointer;transition:transform .2s,box-shadow .2s;
      box-shadow:0 4px 15px rgba(0,0,0,.15);}}
    .apex-metric-card:hover{{transform:translateY(-4px);box-shadow:0 8px 25px rgba(0,0,0,.25);}}
    .apex-metric-icon{{font-size:28px;margin-bottom:8px;opacity:.9;}}
    .apex-metric-value{{font-size:2rem;font-weight:700;line-height:1.1;}}
    .apex-metric-label{{font-size:.8rem;opacity:.85;margin-top:4px;text-transform:uppercase;letter-spacing:.5px;}}
    .apex-metric-sub{{font-size:.75rem;opacity:.7;margin-top:2px;}}
  </style>');"""

    lines = ["DECLARE", "  v_val VARCHAR2(4000);", "BEGIN", css_base,
             '  sys.htp.p(\'<div class="apex-metric-grid">\');']

    for i, m in enumerate(metrics):
        label = m.get("label", f"Metric {i+1}")
        sql = m.get("sql", "SELECT 0 FROM DUAL")
        icon = m.get("icon", "fa-chart-bar")
        color = m.get("color", auto_colors[i % len(auto_colors)])
        prefix = m.get("prefix", "")
        suffix = m.get("suffix", "")
        subtitle = m.get("subtitle", "")
        link_pg = m.get("link_page")

        if style == "gradient":
            bg, text_color = gradient_map.get(color, gradient_map["blue"]) if not color.startswith("#") else (
                f"linear-gradient(135deg,{color},{color}cc)", "#fff"
            )
            card_style = f"background:{bg};color:{text_color};"
            icon_style = f"color:{text_color};"
        elif style == "white":
            accent = _resolve_color(color)
            card_style = f"background:#fff;border-left:4px solid {accent};"
            icon_style = f"color:{accent};"
        else:  # dark
            accent = dark_map.get(color, "#60a5fa") if not color.startswith("#") else color
            card_style = "background:#1e1e2e;color:#e2e8f0;"
            icon_style = f"color:{accent};"

        click_handler = (
            f"onclick=\"apex.navigation.redirect('f?p=&APP_ID.:{link_pg}:&SESSION..');\""
            if link_pg else ""
        )
        subtitle_html = (
            f'<div class=\\"apex-metric-sub\\">{_esc(subtitle)}</div>' if subtitle else ""
        )

        lines.append(f"""
  BEGIN EXECUTE IMMEDIATE '{_esc(sql)}' INTO v_val;
  EXCEPTION WHEN OTHERS THEN v_val := 'N/A'; END;
  sys.htp.p('<div class="apex-metric-card" style="{card_style}" {click_handler}>');
  sys.htp.p('<div class="apex-metric-icon" style="{icon_style}"><span class="fa {icon}"></span></div>');
  sys.htp.p('<div class="apex-metric-value"><span class="apex-counter">' || APEX_ESCAPE.HTML('{_esc(prefix)}' || v_val || '{_esc(suffix)}') || '</span></div>');
  sys.htp.p('<div class="apex-metric-label">{_esc(label)}</div>');
  sys.htp.p('{subtitle_html}');
  sys.htp.p('</div>');""")

    lines.append("  sys.htp.p('</div>');")
    lines.append("""
  sys.htp.p('<script>
    (function(){
      function animateNum(el,dur){
        var raw=el.textContent.replace(/[^0-9.]/g,"");
        var num=parseFloat(raw);
        if(isNaN(num))return;
        var prefix=el.textContent.replace(raw,"").split(num)[0]||"";
        var suffix=el.textContent.split(raw).pop()||"";
        var step=num/30,t=dur/30,cur=0;
        var iv=setInterval(function(){
          cur=Math.min(cur+step,num);
          el.textContent=prefix+(Number.isInteger(num)?Math.round(cur):cur.toFixed(1))+suffix;
          if(cur>=num)clearInterval(iv);
        },t);
      }
      apex.jQuery(document).ready(function(){
        apex.jQuery(".apex-counter").each(function(){animateNum(this,800);});
      });
    })();
  </script>');""")
    lines.append("END;")

    full_plsql = "\n".join(lines)
    try:
        db_apex.plsql(_blk(f"""
wwv_flow_imp_page.create_page_plug(
 p_id=>wwv_flow_imp.id({region_id})

 ,p_flow_id=>wwv_flow.g_flow_id
 ,p_page_id=>{page_id}
,p_plug_name=>'{_esc(region_name)}'
,p_region_template_options=>'#DEFAULT#:t-Region--noPadding:t-Region--hideHeader:t-Region--scrollBody'
,p_plug_template=>{REGION_TMPL_BLANK}
,p_plug_display_sequence=>{sequence}
,p_plug_display_point=>'BODY'
,p_plug_source=>'{_esc(full_plsql)}'
,p_plug_source_type=>'NATIVE_PLSQL'
,p_plug_query_options=>'DERIVED_REPORT_COLUMNS'
);"""))
        session.regions[region_id] = RegionInfo(
            region_id=region_id, page_id=page_id,
            region_name=region_name, region_type="plsql",
        )
        session.track_component("region", region_id)
        return {
            "ok": True,
            "region_id": region_id,
            "metric_count": len(metrics),
            "style": style,
            "page_id": page_id,
        }
    except Exception as e:
        return {"ok": False, "error": str(e)}


# ── Sparkline cards ──────────────────────────────────────────────────────────

def add_sparkline(
    page_id: int,
    region_name: str,
    metrics: list[dict[str, Any]],
    sequence: int = 10,
    columns: int = 4,
) -> dict:
    """Add metric cards with inline mini bar-chart sparklines from a trend SQL."""
    if not session.import_begun:
        return {"ok": False, "error": "No import session. Call create_app first."}
    if page_id not in session.pages:
        return {"ok": False, "error": f"Page {page_id} not in session."}
    if not metrics:
        return {"ok": False, "error": "At least one metric is required."}

    col_pct = {2: "48%", 3: "31%", 4: "23%"}.get(columns, "23%")
    region_id = ids.next(f"sparkline_region_{page_id}_{_esc(region_name)}")

    lines = ["DECLARE",
             "  v_val  VARCHAR2(4000);",
             "  v_bars VARCHAR2(4000);",
             "  v_max  NUMBER;",
             "  v_h    NUMBER;",
             "BEGIN",
             f"""  sys.htp.p('<style>
    .mcp-spark-grid{{display:flex;flex-wrap:wrap;gap:14px;padding:6px 0;}}
    .mcp-spark-card{{flex:1 1 {col_pct};min-width:150px;background:#fff;border-radius:10px;
      padding:16px;box-shadow:0 2px 8px rgba(0,0,0,.08);border-left:4px solid #ccc;}}
    .mcp-spark-top{{display:flex;align-items:center;gap:10px;margin-bottom:8px;}}
    .mcp-spark-icon{{font-size:22px;}}
    .mcp-spark-label{{font-size:.78rem;color:#777;text-transform:uppercase;letter-spacing:.4px;}}
    .mcp-spark-value{{font-size:1.8rem;font-weight:700;color:#333;margin-bottom:8px;}}
    .mcp-spark-bars{{display:flex;align-items:flex-end;gap:3px;height:36px;}}
    .mcp-spark-bar{{flex:1;border-radius:2px 2px 0 0;min-height:3px;opacity:.85;}}
  </style>');""",
             '  sys.htp.p(\'<div class="mcp-spark-grid">\');']

    for i, m in enumerate(metrics):
        label = m.get("label", f"Metric {i+1}")
        sql = m.get("sql", "SELECT 0 FROM DUAL")
        trend_sql = m.get("trend_sql", "")
        icon = m.get("icon", "fa-chart-line")
        color = _resolve_color(m.get("color", "blue"))
        suffix = m.get("suffix", "")
        prefix = m.get("prefix", "")

        lines.append(f"""
  BEGIN EXECUTE IMMEDIATE '{_esc(sql)}' INTO v_val;
  EXCEPTION WHEN OTHERS THEN v_val := 'N/A'; END;
  sys.htp.p('<div class="mcp-spark-card" style="border-left-color:{color}">');
  sys.htp.p('<div class="mcp-spark-top">');
  sys.htp.p('<span class="mcp-spark-icon fa {icon}" style="color:{color}"></span>');
  sys.htp.p('<span class="mcp-spark-label">{_esc(label)}</span>');
  sys.htp.p('</div>');
  sys.htp.p('<div class="mcp-spark-value">{_esc(prefix)}' || APEX_ESCAPE.HTML(v_val) || '{_esc(suffix)}</div>');""")

        if trend_sql:
            lines.append(f"""
  v_bars := '';
  v_max := 1;
  BEGIN
    EXECUTE IMMEDIATE 'SELECT NVL(MAX(VALUE),1) FROM ({_esc(trend_sql)})' INTO v_max;
    IF v_max = 0 THEN v_max := 1; END IF;
    FOR r IN (SELECT VALUE FROM ({trend_sql})) LOOP
      v_h := GREATEST(ROUND(r.VALUE / v_max * 34), 3);
      v_bars := v_bars || '<div class="mcp-spark-bar" style="height:' || v_h || 'px;background:{color}"></div>';
    END LOOP;
  EXCEPTION WHEN OTHERS THEN v_bars := '';
  END;
  sys.htp.p('<div class="mcp-spark-bars">' || v_bars || '</div>');""")
        else:
            lines.append("  sys.htp.p('<div class=\"mcp-spark-bars\"></div>');")
        lines.append("  sys.htp.p('</div>');")

    lines.append("  sys.htp.p('</div>');")
    lines.append("END;")
    full_plsql = "\n".join(lines)

    try:
        db_apex.plsql(_blk(f"""
wwv_flow_imp_page.create_page_plug(
 p_id=>wwv_flow_imp.id({region_id})

 ,p_flow_id=>wwv_flow.g_flow_id
 ,p_page_id=>{page_id}
,p_plug_name=>'{_esc(region_name)}'
,p_region_template_options=>'#DEFAULT#:t-Region--noPadding:t-Region--hideHeader:t-Region--scrollBody'
,p_plug_template=>{REGION_TMPL_BLANK}
,p_plug_display_sequence=>{sequence}
,p_plug_display_point=>'BODY'
,p_plug_source=>'{_esc(full_plsql)}'
,p_plug_source_type=>'NATIVE_PLSQL'
,p_plug_query_options=>'DERIVED_REPORT_COLUMNS'
);"""))
        session.regions[region_id] = RegionInfo(
            region_id=region_id, page_id=page_id,
            region_name=region_name, region_type="sparkline",
        )
        session.charts[region_id] = ChartInfo(
            region_id=region_id, page_id=page_id,
            region_name=region_name, chart_type="sparkline",
        )
        session.track_component("region", region_id)
        return {
            "ok": True,
            "region_id": region_id,
            "metric_count": len(metrics),
            "page_id": page_id,
        }
    except Exception as e:
        return {"ok": False, "error": str(e)}

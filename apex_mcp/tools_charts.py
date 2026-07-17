"""Advanced chart tools — thin specializations of JET chart configurations.

10 chart variants: stacked, combo, pareto, scatter, range, area, animated_counter,
gradient_donut, mini_charts_row, bubble. Most delegate to ``tools_visual.add_jet_chart``
with a preset ``chart_type`` and additional series when needed; the few that
don't fit the JET model (animated_counter, gradient_donut, mini_charts_row)
render their own NATIVE_PLSQL HTML block.
"""
from __future__ import annotations

from typing import Any, Optional

from .db import db_apex
from .ids import ids
from .session import session, RegionInfo, ChartInfo
from .templates import REGION_TMPL_STANDARD, REGION_TMPL_BLANK
from .tools_visual import _resolve_color, add_jet_chart
from .utils import _esc, _blk, _sql_to_varchar2


def _precheck(page_id: int) -> dict | None:
    if not session.import_begun:
        return {"ok": False, "error": "No import session. Call create_app first."}
    if page_id not in session.pages:
        return {"ok": False, "error": f"Page {page_id} not in session."}
    return None


# ── Stacked / combo / area / range / pareto / scatter / bubble ───────────────
# Each wraps add_jet_chart with a preset chart_type.

def add_stacked_chart(page_id: int, region_name: str, sql_query: str,
                     label_column: str = "LABEL", value_column: str = "VALUE",
                     extra_series: Optional[list[dict]] = None,
                     series_name: str = "", height: int = 380,
                     y_axis_title: str = "", x_axis_title: str = "",
                     sequence: int = 20) -> dict:
    """Stacked bar chart — base series + additional ``extra_series`` stacked on top."""
    return add_jet_chart(
        page_id=page_id, region_name=region_name, chart_type="bar",
        sql_query=sql_query, label_column=label_column, value_column=value_column,
        series_name=series_name, height=height,
        y_axis_title=y_axis_title, x_axis_title=x_axis_title,
        sequence=sequence, extra_series=extra_series,
    )


def add_combo_chart(page_id: int, region_name: str, sql_query: str,
                    line_series_sql: str, label_column: str = "LABEL",
                    value_column: str = "VALUE", line_value_column: str = "VALUE",
                    height: int = 400, y_axis_title: str = "",
                    x_axis_title: str = "", sequence: int = 20) -> dict:
    """Combo chart: bar series (sql_query) + line series (line_series_sql)."""
    return add_jet_chart(
        page_id=page_id, region_name=region_name, chart_type="combo",
        sql_query=sql_query, label_column=label_column, value_column=value_column,
        height=height, y_axis_title=y_axis_title, x_axis_title=x_axis_title,
        sequence=sequence,
        extra_series=[{
            "sql": line_series_sql, "value_column": line_value_column,
            "label_column": label_column, "series_name": "Line",
        }],
    )


def add_area_chart(page_id: int, region_name: str, sql_query: str,
                   label_column: str = "LABEL", value_column: str = "VALUE",
                   series_name: str = "", height: int = 380,
                   y_axis_title: str = "", x_axis_title: str = "",
                   sequence: int = 20) -> dict:
    """Filled area chart."""
    return add_jet_chart(
        page_id=page_id, region_name=region_name, chart_type="area",
        sql_query=sql_query, label_column=label_column, value_column=value_column,
        series_name=series_name, height=height,
        y_axis_title=y_axis_title, x_axis_title=x_axis_title, sequence=sequence,
    )


def add_pareto_chart(page_id: int, region_name: str, sql_query: str,
                    label_column: str = "LABEL", value_column: str = "VALUE",
                    cumulative_column: str = "CUMULATIVE", height: int = 400,
                    sequence: int = 20) -> dict:
    """Pareto chart: bar series + cumulative percentage line. sql_query must include cumulative_column."""
    return add_jet_chart(
        page_id=page_id, region_name=region_name, chart_type="combo",
        sql_query=sql_query, label_column=label_column, value_column=value_column,
        height=height, sequence=sequence,
        extra_series=[{
            "sql": sql_query, "value_column": cumulative_column,
            "label_column": label_column, "series_name": "Cumulative %",
        }],
    )


def add_scatter_plot(page_id: int, region_name: str, sql_query: str,
                     x_column: str = "X", y_column: str = "Y",
                     series_name: str = "", height: int = 400,
                     y_axis_title: str = "", x_axis_title: str = "",
                     sequence: int = 20) -> dict:
    """Scatter plot. SQL returns X + Y columns. Rendered as JET 'scatter'."""
    if not session.import_begun:
        return {"ok": False, "error": "No import session. Call create_app first."}
    if page_id not in session.pages:
        return {"ok": False, "error": f"Page {page_id} not in session."}
    if not sql_query.strip():
        return {"ok": False, "error": "sql_query is required."}

    region_id = ids.next(f"scatter_region_{page_id}_{_esc(region_name)}")
    chart_id = ids.next(f"scatter_chart_{page_id}_{_esc(region_name)}")
    series_id = ids.next(f"scatter_series_{page_id}_{_esc(region_name)}")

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
);"""))
        db_apex.plsql(_blk(f"""
wwv_flow_imp_page.create_jet_chart(
 p_id=>wwv_flow_imp.id({chart_id})

 ,p_flow_id=>wwv_flow.g_flow_id
 ,p_page_id=>{page_id}
,p_region_id=>wwv_flow_imp.id({region_id})
,p_chart_type=>'scatter'
,p_height=>'{height}'
,p_legend_rendered=>'on'
,p_legend_position=>'end'
,p_tooltip_rendered=>'Y'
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
,p_items_value_column_name=>'{_esc(y_column.upper())}'
,p_items_label_column_name=>'{_esc(x_column.upper())}'
,p_items_x_column_name=>'{_esc(x_column.upper())}'
);"""))
        session.regions[region_id] = RegionInfo(region_id=region_id, page_id=page_id,
                                                region_name=region_name, region_type="scatter")
        session.charts[region_id] = ChartInfo(region_id=region_id, page_id=page_id,
                                             region_name=region_name, chart_type="scatter")
        session.track_component("region", region_id)
        return {"ok": True, "region_id": region_id, "chart_id": chart_id,
                "chart_type": "scatter", "page_id": page_id}
    except Exception as e:
        return {"ok": False, "error": str(e)}


def add_bubble_chart(page_id: int, region_name: str, sql_query: str,
                     x_column: str = "X", y_column: str = "Y",
                     z_column: str = "Z", series_name: str = "",
                     height: int = 400, sequence: int = 20) -> dict:
    """Bubble chart (scatter with size = z_column)."""
    if not session.import_begun:
        return {"ok": False, "error": "No import session. Call create_app first."}
    if page_id not in session.pages:
        return {"ok": False, "error": f"Page {page_id} not in session."}

    region_id = ids.next(f"bubble_region_{page_id}_{_esc(region_name)}")
    chart_id = ids.next(f"bubble_chart_{page_id}_{_esc(region_name)}")
    series_id = ids.next(f"bubble_series_{page_id}_{_esc(region_name)}")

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
);"""))
        db_apex.plsql(_blk(f"""
wwv_flow_imp_page.create_jet_chart(
 p_id=>wwv_flow_imp.id({chart_id})

 ,p_flow_id=>wwv_flow.g_flow_id
 ,p_page_id=>{page_id}
,p_region_id=>wwv_flow_imp.id({region_id})
,p_chart_type=>'bubble'
,p_height=>'{height}'
,p_legend_rendered=>'on'
,p_legend_position=>'end'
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
,p_items_value_column_name=>'{_esc(y_column.upper())}'
,p_items_x_column_name=>'{_esc(x_column.upper())}'
,p_items_z_column_name=>'{_esc(z_column.upper())}'
);"""))
        session.regions[region_id] = RegionInfo(region_id=region_id, page_id=page_id,
                                                region_name=region_name, region_type="bubble")
        session.track_component("region", region_id)
        return {"ok": True, "region_id": region_id, "page_id": page_id, "chart_type": "bubble"}
    except Exception as e:
        return {"ok": False, "error": str(e)}


def add_range_chart(page_id: int, region_name: str, sql_query: str,
                    label_column: str = "LABEL",
                    low_column: str = "LOW", high_column: str = "HIGH",
                    height: int = 380, sequence: int = 20) -> dict:
    """Range chart — bars with min/max extents per label."""
    if not session.import_begun:
        return {"ok": False, "error": "No import session. Call create_app first."}
    if page_id not in session.pages:
        return {"ok": False, "error": f"Page {page_id} not in session."}

    region_id = ids.next(f"range_region_{page_id}_{_esc(region_name)}")
    chart_id = ids.next(f"range_chart_{page_id}_{_esc(region_name)}")
    series_id = ids.next(f"range_series_{page_id}_{_esc(region_name)}")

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
);"""))
        db_apex.plsql(_blk(f"""
wwv_flow_imp_page.create_jet_chart(
 p_id=>wwv_flow_imp.id({chart_id})

 ,p_flow_id=>wwv_flow.g_flow_id
 ,p_page_id=>{page_id}
,p_region_id=>wwv_flow_imp.id({region_id})
,p_chart_type=>'range'
,p_height=>'{height}'
,p_legend_rendered=>'off'
,p_tooltip_rendered=>'Y'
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
,p_items_label_column_name=>'{_esc(label_column.upper())}'
,p_items_low_column_name=>'{_esc(low_column.upper())}'
,p_items_high_column_name=>'{_esc(high_column.upper())}'
);"""))
        session.regions[region_id] = RegionInfo(region_id=region_id, page_id=page_id,
                                                region_name=region_name, region_type="range_chart")
        session.track_component("region", region_id)
        return {"ok": True, "region_id": region_id, "page_id": page_id, "chart_type": "range"}
    except Exception as e:
        return {"ok": False, "error": str(e)}


# ── HTML-rendered charts (don't use JET) ────────────────────────────────────

def add_animated_counter(page_id: int, region_name: str, sql_query: str,
                        label: str, color: str = "blue",
                        suffix: str = "", prefix: str = "",
                        duration_ms: int = 1500,
                        custom_css: str = "", sequence: int = 10) -> dict:
    """Single number that animates from 0 → target on page load. Pure HTML+JS."""
    err = _precheck(page_id)
    if err:
        return err
    region_id = ids.next(f"counter_{page_id}_{_esc(region_name)}")
    clr = _resolve_color(color)
    extra_css = _esc(custom_css) if custom_css else ""

    plsql = f"""DECLARE v_val VARCHAR2(200);
BEGIN
  BEGIN EXECUTE IMMEDIATE '{_esc(sql_query)}' INTO v_val;
  EXCEPTION WHEN OTHERS THEN v_val := '0'; END;
  sys.htp.p('<style>
    .mcp-ctr{{text-align:center;padding:24px;background:#fff;border-radius:10px;
      box-shadow:0 2px 8px rgba(0,0,0,.08);color:#333;}}
    .mcp-ctr-val{{font-size:3rem;font-weight:800;color:{clr};line-height:1;}}
    .mcp-ctr-lbl{{font-size:.85rem;color:#888;margin-top:8px;text-transform:uppercase;letter-spacing:.5px;}}
    {extra_css}
  </style>');
  sys.htp.p('<div class="mcp-ctr">');
  sys.htp.p('<div class="mcp-ctr-val" data-target="' || v_val || '">{_esc(prefix)}0{_esc(suffix)}</div>');
  sys.htp.p('<div class="mcp-ctr-lbl">{_esc(label)}</div>');
  sys.htp.p('</div>');
  sys.htp.p('<script>(function(){{
    var els=document.querySelectorAll(''.mcp-ctr-val[data-target]'');
    els.forEach(function(el){{
      var tgt=parseFloat(el.getAttribute(''data-target'').replace(/[^0-9.]/g,''''));
      if(isNaN(tgt))return;
      var step=tgt/30,cur=0,iv=setInterval(function(){{
        cur=Math.min(cur+step,tgt);
        el.textContent=''{_esc(prefix)}''+(Number.isInteger(tgt)?Math.round(cur):cur.toFixed(1))+''{_esc(suffix)}'';
        if(cur>=tgt)clearInterval(iv);
      }},{duration_ms}/30);
    }});
  }})();</script>');
END;"""

    try:
        db_apex.plsql(_blk(f"""
wwv_flow_imp_page.create_page_plug(
 p_id=>wwv_flow_imp.id({region_id})

 ,p_flow_id=>wwv_flow.g_flow_id
 ,p_page_id=>{page_id}
,p_plug_name=>'{_esc(region_name)}'
,p_region_template_options=>'#DEFAULT#:t-Region--noPadding:t-Region--hideHeader'
,p_plug_template=>{REGION_TMPL_BLANK}
,p_plug_display_sequence=>{sequence}
,p_plug_display_point=>'BODY'
,p_plug_source=>'{_esc(plsql)}'
,p_plug_source_type=>'NATIVE_PLSQL'
,p_plug_query_options=>'DERIVED_REPORT_COLUMNS'
);"""))
        session.regions[region_id] = RegionInfo(region_id=region_id, page_id=page_id,
                                                region_name=region_name, region_type="counter")
        session.track_component("region", region_id)
        return {"ok": True, "region_id": region_id, "page_id": page_id}
    except Exception as e:
        return {"ok": False, "error": str(e)}


def add_gradient_donut(page_id: int, region_name: str, sql_query: str,
                      label_column: str = "LABEL", value_column: str = "VALUE",
                      height: int = 320, sequence: int = 20) -> dict:
    """Donut chart with gradient-styled slices (uses JET donut)."""
    return add_jet_chart(
        page_id=page_id, region_name=region_name, chart_type="donut",
        sql_query=sql_query, label_column=label_column, value_column=value_column,
        height=height, sequence=sequence,
    )


def add_mini_charts_row(page_id: int, region_name: str, charts: list[dict],
                       columns: int = 3, sequence: int = 10) -> dict:
    """Row of small charts (one per dict in ``charts``). Each dict: {region_name, sql, label_column, value_column, chart_type}."""
    err = _precheck(page_id)
    if err:
        return err
    if not charts:
        return {"ok": False, "error": "At least one chart required."}

    created: list[int] = []
    failed: list[dict] = []
    base_seq = sequence
    for i, c in enumerate(charts):
        r = add_jet_chart(
            page_id=page_id,
            region_name=c.get("region_name", f"{region_name} {i+1}"),
            chart_type=c.get("chart_type", "bar"),
            sql_query=c.get("sql", "SELECT 'x' LABEL, 0 VALUE FROM DUAL"),
            label_column=c.get("label_column", "LABEL"),
            value_column=c.get("value_column", "VALUE"),
            height=c.get("height", 180),
            sequence=base_seq + i,
        )
        if r.get("ok"):
            created.append(r["region_id"])
        else:
            failed.append({"index": i, "error": r.get("error")})
    return {
        "ok": len(failed) == 0,
        "created_region_ids": created,
        "failed": failed,
        "page_id": page_id,
    }

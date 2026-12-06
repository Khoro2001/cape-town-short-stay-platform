"""Generate the Power BI Project (PBIP) for the Cape Town short-stay platform.

Report-as-code: this script writes the semantic model (TMDL) and the report (PBIR JSON) so the
whole report lives in Git as readable text. The model reads the gold tables that the pipeline
publishes to powerbi/data on every run.
"""
from __future__ import annotations

import json
import shutil
import uuid
from pathlib import Path

NAME = "CapeTownShortStay"
ROOT = Path(__file__).resolve().parent
REPORT = ROOT / f"{NAME}.Report"
MODEL = ROOT / f"{NAME}.SemanticModel"
RAW = "https://raw.githubusercontent.com/Khoro2001/cape-town-short-stay-platform/main/powerbi/data/"
S = "https://developer.microsoft.com/json-schemas/fabric"
NS = uuid.UUID("3b7c1d52-8e4f-4a19-9c2d-6f0e5a7b8c91")


def gid(*parts: str) -> str:
    """Stable GUID so regenerating the project produces no noise in Git diffs."""
    return str(uuid.uuid5(NS, "/".join(parts)))


def write(path: Path, content) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    if not isinstance(content, str):
        content = json.dumps(content, indent=2, ensure_ascii=False)
    path.write_text(content + "\n", encoding="utf-8", newline="\n")


# ---------------------------------------------------------------------------
# Semantic model (TMDL)
# ---------------------------------------------------------------------------
s, i, d, b, dt = "string", "int64", "double", "boolean", "dateTime"
TABLES = {
    "listings": [("listing_id", i), ("suburb", s), ("ward", s), ("room_type", s), ("property_type", s), ("bedrooms", i),
                 ("accommodates", i), ("price_zar", d), ("rating", d), ("reviews_ltm", i), ("est_nights_booked", i),
                 ("est_revenue_zar", d), ("lat", d), ("lon", d), ("unavailable_30", d), ("unavailable_90", d),
                 ("is_superhost", b), ("has_licence", b), ("host_listing_count", i), ("instant_bookable", b),
                 ("comp_p50", d), ("comp_level", s)],
    "suburbs": [("suburb", s), ("listings", i), ("active_listings", i), ("entire_home_share", d), ("median_price", d),
                ("median_nights_booked", d), ("est_revenue_zar", d), ("avg_rating", d), ("licensed_share", d),
                ("multi_listing_host_share", d), ("forward_unavailable_90", d), ("reviews_12m", i), ("lat", d), ("lon", d),
                ("hotels_2km", i), ("guest_houses_2km", i), ("attractions_2km", i), ("km_to_beach", d)],
    "map_places": [("osm", s), ("group_name", s), ("kind", s), ("name", s), ("lat", d), ("lon", d), ("stars", s), ("rooms", i)],
    "portfolio": [("id", s), ("name", s), ("suburb", s), ("room_type", s), ("bedrooms", i), ("nightly_rate", d), ("owner", s),
                  ("fee_pct", d), ("since", dt), ("bed_band", s), ("comps", i), ("comp_level", s), ("comp_p25", d),
                  ("comp_p50", d), ("comp_p75", d), ("comp_nights", d), ("forward_unavailable_90", d)],
    "opportunities": [("listing_id", i), ("listing_url", s), ("listing_name", s), ("suburb", s), ("room_type", s),
                      ("bedrooms", i), ("price_zar", d), ("comp_p50", d), ("price_index", d), ("rating", d),
                      ("reviews_ltm", i), ("est_nights_booked", i), ("est_revenue_zar", d), ("unavailable_90", d),
                      ("suburb_unavailable_90", d), ("revenue_gap_zar", d), ("reasons", s)],
    "monthly_reviews": [("month", dt), ("reviews", i), ("listings_reviewed", i)],
    "forward_by_month": [("month", dt), ("suburb", s), ("nights", i), ("unavailable_share", d)],
    "review_themes": [("theme", s), ("suburb", s), ("mentions", i), ("complaints", i), ("reviews", i)],
    "host_segments": [("segment", s), ("sort_key", i), ("hosts", i), ("listings", i), ("est_revenue_zar", d)],
    "quality": [("rule", s), ("severity", s), ("failures", i)],
}
PATHS = {t: f"{t}.csv" for t in TABLES}
M_TYPES = {"string": "type text", "int64": "Int64.Type", "double": "type number", "dateTime": "type date", "boolean": "type logical"}
FORMATS = {c: "#,0" for c in ("price_zar", "est_revenue_zar", "median_price", "nightly_rate", "comp_p25", "comp_p50",
                              "comp_p75", "revenue_gap_zar")}
FORMATS.update({c: "0%" for c in ("entire_home_share", "licensed_share", "multi_listing_host_share", "forward_unavailable_90",
                                  "unavailable_30", "unavailable_90", "suburb_unavailable_90", "unavailable_share")})
FORMATS.update({"month": "mmm yyyy", "since": "yyyy-mm-dd"})
SORT_BY = {("host_segments", "segment"): "sort_key"}
LS, SB, PF, OP, MR, FW, RT, HS, QC = ("listings", "suburbs", "portfolio", "opportunities", "monthly_reviews",
                                      "forward_by_month", "review_themes", "host_segments", "quality")
ACTIVE = "listings[reviews_ltm] > 0, listings[price_zar] >= 150, listings[price_zar] <= 100000"
MEASURES = {
    LS: [
        ("Listings", "COUNTROWS ( listings )", "#,0"),
        ("Active Listings", f"CALCULATE ( COUNTROWS ( listings ), {ACTIVE} )", "#,0"),
        ("Median Price", f"CALCULATE ( MEDIAN ( listings[price_zar] ), {ACTIVE} )", "R #,0"),
        ("Market Revenue", "SUM ( listings[est_revenue_zar] )", "R #,0"),
        ("Median Nights Booked", f"CALCULATE ( MEDIAN ( listings[est_nights_booked] ), {ACTIVE} )", "#,0"),
        ("Booked Next 90 Days", "AVERAGE ( listings[unavailable_90] )", "0%"),
        ("Avg Rating", "AVERAGE ( listings[rating] )", "0.00"),
        ("Superhost Share", "DIVIDE ( CALCULATE ( COUNTROWS ( listings ), listings[is_superhost] = TRUE () ), [Listings] )", "0%"),
        ("Priced Below Comps", f"CALCULATE ( COUNTROWS ( listings ), {ACTIVE}, listings[price_zar] < listings[comp_p50] * 0.8 )", "#,0"),
    ],
    PF: [
        ("Properties", "COUNTROWS ( portfolio )", "#,0"),
        ("Underpriced", "CALCULATE ( COUNTROWS ( portfolio ), FILTER ( portfolio, portfolio[nightly_rate] < portfolio[comp_p25] ) )", "#,0"),
        ("Overpriced", "CALCULATE ( COUNTROWS ( portfolio ), FILTER ( portfolio, portfolio[nightly_rate] > portfolio[comp_p75] ) )", "#,0"),
        ("Projected Revenue", "SUMX ( portfolio, portfolio[nightly_rate] * portfolio[comp_nights] )", "R #,0"),
        ("Revenue Upside", "SUMX ( portfolio, MAX ( portfolio[comp_p25] - portfolio[nightly_rate], 0 ) * portfolio[comp_nights] )", "R #,0"),
        ("Management Fees", "SUMX ( portfolio, portfolio[nightly_rate] * portfolio[comp_nights] * portfolio[fee_pct] / 100 )", "R #,0"),
    ],
    OP: [("Leads", "COUNTROWS ( opportunities )", "#,0"),
         ("Lead Revenue Gap", "SUM ( opportunities[revenue_gap_zar] )", "R #,0")],
    MR: [("Reviews", "SUM ( monthly_reviews[reviews] )", "#,0")],
    FW: [("Nights Unavailable", "DIVIDE ( SUMX ( forward_by_month, forward_by_month[nights] * forward_by_month[unavailable_share] ), SUM ( forward_by_month[nights] ) )", "0%")],
    RT: [("Mention Rate", "DIVIDE ( SUM ( review_themes[mentions] ), SUM ( review_themes[reviews] ) )", "0.0%"),
         ("Complaint Rate", "DIVIDE ( SUM ( review_themes[complaints] ), SUM ( review_themes[mentions] ) )", "0.0%")],
    HS: [("Host Listings", "SUM ( host_segments[listings] )", "#,0")],
    QC: [("Failed Rules", "CALCULATE ( COUNTROWS ( quality ), quality[failures] > 0 )", "#,0")],
}
RELATIONSHIPS = [("listings", "suburb", "suburbs", "suburb"), ("portfolio", "suburb", "suburbs", "suburb"),
                 ("opportunities", "suburb", "suburbs", "suburb")]


def q(name: str) -> str:
    return f"'{name}'" if any(c in name for c in " %()-") else name


def table_tmdl(table: str, cols: list[tuple[str, str]]) -> str:
    t = "\t"
    out = [f"table {table}", f"{t}lineageTag: {gid(table)}", ""]
    for mname, expr, fmt in MEASURES.get(table, []):
        out.append(f"{t}measure {q(mname)} = {expr}")
        if fmt:
            out.append(f"{t*2}formatString: {fmt}")
        out.append(f"{t*2}lineageTag: {gid(table, 'm', mname)}")
        out.append("")
    for col, dtype in cols:
        out.append(f"{t}column {col}")
        out.append(f"{t*2}dataType: {dtype}")
        if col in FORMATS:
            out.append(f"{t*2}formatString: {FORMATS[col]}")
        out.append(f"{t*2}lineageTag: {gid(table, col)}")
        out.append(f"{t*2}summarizeBy: none")
        out.append(f"{t*2}sourceColumn: {col}")
        if (table, col) in SORT_BY:
            out.append(f"{t*2}sortByColumn: {SORT_BY[(table, col)]}")
        out.append("")
        out.append(f"{t*2}annotation SummarizationSetBy = User")
        out.append("")
    names = ", ".join(f'"{c}"' for c, _ in cols)
    types = ", ".join(f'{{"{c}", {M_TYPES[d]}}}' for c, d in cols)
    m = [
        "let",
        f'    Source = Csv.Document(Web.Contents("{RAW}{PATHS[table]}"), [Delimiter = ",", Encoding = 65001, QuoteStyle = QuoteStyle.Csv]),',
        "    Promoted = Table.PromoteHeaders(Source, [PromoteAllScalars = true]),",
        f"    Selected = Table.SelectColumns(Promoted, {{{names}}}, MissingField.UseNull),",
        "    Blanks = Table.ReplaceValue(Selected, \"\", null, Replacer.ReplaceValue, Table.ColumnNames(Selected)),",
        f'    Typed = Table.TransformColumnTypes(Blanks, {{{types}}}, "en-US")',
        "in",
        "    Typed",
    ]
    out.append(f"{t}partition {table} = m")
    out.append(f"{t*2}mode: import")
    out.append(f"{t*2}source =")
    out.extend(f"{t*4}{line}" for line in m)
    out.append("")
    return "\n".join(out)


def build_model() -> None:
    write(MODEL / "definition.pbism", {
        "$schema": f"{S}/item/semanticModel/definitionProperties/1.0.0/schema.json",
        "version": "4.0", "settings": {}})
    write(MODEL / ".platform", {
        "$schema": f"{S}/gitIntegration/platformProperties/2.0.0/schema.json",
        "metadata": {"type": "SemanticModel", "displayName": NAME},
        "config": {"version": "2.0", "logicalId": gid("model")}})
    d = MODEL / "definition"
    write(d / "database.tmdl", "database\n\tcompatibilityLevel: 1567\n")
    refs = "\n".join(f"ref table {t}" for t in TABLES)
    write(d / "model.tmdl",
          "model Model\n\tculture: en-US\n\tdefaultPowerBIDataSourceVersion: powerBI_V3\n"
          "\tsourceQueryCulture: en-US\n\tdataAccessOptions\n\t\tlegacyRedirects\n\t\treturnErrorValuesAsNull\n\n"
          "annotation PBI_QueryOrder = " + json.dumps(list(TABLES)) + "\n\n"
          f"{refs}\n")
    for table, cols in TABLES.items():
        write(d / "tables" / f"{table}.tmdl", table_tmdl(table, cols))
    rels = [f"relationship {gid('rel', f, fc)}\n\tfromColumn: {f}.{fc}\n\ttoColumn: {t}.{tc}\n"
            for f, fc, t, tc in RELATIONSHIPS]
    if rels:
        write(d / "relationships.tmdl", "\n".join(rels))


# ---------------------------------------------------------------------------
# Report (PBIR)
# ---------------------------------------------------------------------------
def lit(v) -> dict:
    if isinstance(v, bool):
        s = "true" if v else "false"
    elif isinstance(v, (int, float)):
        s = f"{v}D"
    else:
        s = "'" + str(v).replace("'", "''") + "'"
    return {"expr": {"Literal": {"Value": s}}}


def col(table: str, column: str) -> dict:
    return {"field": {"Column": {"Expression": {"SourceRef": {"Entity": table}}, "Property": column}},
            "queryRef": f"{table}.{column}", "nativeQueryRef": column}


def measure(table: str, name: str) -> dict:
    return {"field": {"Measure": {"Expression": {"SourceRef": {"Entity": table}}, "Property": name}},
            "queryRef": f"{table}.{name}", "nativeQueryRef": name}


def title(text: str) -> dict:
    return {"title": [{"properties": {"show": lit(True), "text": lit(text)}}]}


def visual(name, vtype, x, y, w, h, roles: dict, heading=None, objects=None, z=0):
    v = {"visualType": vtype,
         "query": {"queryState": {role: {"projections": projs} for role, projs in roles.items()}},
         "drillFilterOtherVisuals": True}
    if objects:
        v["objects"] = objects
    if heading:
        v["visualContainerObjects"] = title(heading)
    return name, {
        "$schema": f"{S}/item/report/definition/visualContainer/1.0.0/schema.json",
        "name": name,
        "position": {"x": x, "y": y, "z": z, "width": w, "height": h, "tabOrder": z},
        "visual": v,
    }


def slicer(name, x, y, w, h, table, column, heading):
    return visual(name, "slicer", x, y, w, h, {"Values": [col(table, column)]}, heading,
                  objects={"data": [{"properties": {"mode": lit("Dropdown")}}]})


def card(name, x, y, w, h, table, m, heading):
    return visual(name, "card", x, y, w, h, {"Values": [measure(table, m)]}, heading)


def colour_rule(table, colour_measure, prop="fill", obj="dataPoint", metadata=None):
    sel = {"data": [{"dataViewWildcard": {"matchingOption": 1}}]}
    if metadata:
        sel["metadata"] = metadata
    return {obj: [{"properties": {prop: {"solid": {"color": {"expr": {"Measure": {
        "Expression": {"SourceRef": {"Entity": table}}, "Property": colour_measure}}}}}}, "selector": sel}]}


PAGES = {
    "market": ("Market", [
        slicer("slicerType", 20, 16, 220, 64, LS, "room_type", "Room type"),
        card("cardListings", 256, 16, 160, 64, LS, "Active Listings", "Active listings"),
        card("cardPrice", 432, 16, 160, 64, LS, "Median Price", "Median nightly price"),
        card("cardRevenue", 608, 16, 180, 64, LS, "Market Revenue", "Market revenue a year"),
        card("cardNights", 804, 16, 160, 64, LS, "Median Nights Booked", "Nights booked a year"),
        card("cardAhead", 980, 16, 140, 64, LS, "Booked Next 90 Days", "Next 90 days booked"),
        card("cardRating", 1136, 16, 124, 64, LS, "Avg Rating", "Average rating"),
        visual("lineReviews", "lineChart", 20, 96, 620, 290, {"Category": [col(MR, "month")], "Y": [measure(MR, "Reviews")]},
               "Guest stays by month (reviews)"),
        visual("colForward", "clusteredColumnChart", 660, 96, 600, 290,
               {"Category": [col(FW, "month")], "Y": [measure(FW, "Nights Unavailable")]}, "Nights already booked ahead, by month"),
        visual("mapSuburbs", "map", 20, 402, 620, 298,
               {"Category": [col(SB, "suburb")], "X": [col(SB, "lon")], "Y": [col(SB, "lat")], "Size": [col(SB, "listings")]},
               "Listings by suburb"),
        visual("barHosts", "clusteredColumnChart", 660, 402, 600, 298,
               {"Category": [col(HS, "segment")], "Y": [measure(HS, "Host Listings")]}, "Listings by host portfolio size"),
    ]),
    "suburbs": ("Suburbs", [
        slicer("slicerSuburb", 20, 16, 260, 64, SB, "suburb", "Suburb"),
        visual("tableSuburbs", "tableEx", 20, 96, 1240, 604, {"Values": [
            col(SB, "suburb"), col(SB, "listings"), col(SB, "active_listings"), col(SB, "entire_home_share"), col(SB, "median_price"),
            col(SB, "median_nights_booked"), col(SB, "est_revenue_zar"), col(SB, "forward_unavailable_90"), col(SB, "avg_rating"),
            col(SB, "multi_listing_host_share"), col(SB, "hotels_2km"), col(SB, "attractions_2km"), col(SB, "km_to_beach")]}, "Suburb scorecard"),
    ]),
    "portfolio": ("Portfolio", [
        slicer("slicerOwner", 20, 16, 240, 64, PF, "owner", "Owner"),
        card("cardProps", 276, 16, 150, 64, PF, "Properties", "Properties"),
        card("cardUnder", 442, 16, 150, 64, PF, "Underpriced", "Underpriced"),
        card("cardOver", 608, 16, 150, 64, PF, "Overpriced", "Overpriced"),
        card("cardProj", 774, 16, 160, 64, PF, "Projected Revenue", "Projected revenue"),
        card("cardUpside", 950, 16, 150, 64, PF, "Revenue Upside", "Upside a year"),
        card("cardFees", 1116, 16, 144, 64, PF, "Management Fees", "Fees a year"),
        visual("tablePortfolio", "tableEx", 20, 96, 1240, 604, {"Values": [
            col(PF, "id"), col(PF, "name"), col(PF, "owner"), col(PF, "suburb"), col(PF, "bedrooms"), col(PF, "nightly_rate"),
            col(PF, "comp_p25"), col(PF, "comp_p50"), col(PF, "comp_p75"), col(PF, "comps"), col(PF, "comp_level"),
            col(PF, "forward_unavailable_90")]}, "Managed properties against comparable listings (properties fictional, market real)"),
    ]),
    "leads": ("Owner leads", [
        slicer("slicerLeadSuburb", 20, 16, 240, 64, OP, "suburb", "Suburb"),
        card("cardLeads", 276, 16, 180, 64, OP, "Leads", "Leads"),
        card("cardGap", 472, 16, 220, 64, OP, "Lead Revenue Gap", "Revenue gap a year"),
        visual("tableLeads", "tableEx", 20, 96, 1240, 604, {"Values": [
            col(OP, "listing_id"), col(OP, "listing_name"), col(OP, "suburb"), col(OP, "bedrooms"), col(OP, "price_zar"),
            col(OP, "comp_p50"), col(OP, "rating"), col(OP, "est_nights_booked"), col(OP, "unavailable_90"),
            col(OP, "revenue_gap_zar"), col(OP, "reasons")]}, "Single-listing hosts priced below comps or rated under 4.6"),
    ]),
    "guests": ("Guests", [
        slicer("slicerThemeSuburb", 20, 16, 260, 64, RT, "suburb", "Suburb (blank = all of Cape Town)"),
        visual("barMention", "clusteredBarChart", 20, 96, 610, 604,
               {"Category": [col(RT, "theme")], "Y": [measure(RT, "Mention Rate")]}, "Share of reviews mentioning each topic"),
        visual("barComplaint", "clusteredBarChart", 650, 96, 610, 604,
               {"Category": [col(RT, "theme")], "Y": [measure(RT, "Complaint Rate")]}, "Share of mentions that are complaints"),
    ]),
    "quality": ("Data quality", [
        card("cardFailed", 20, 16, 220, 64, QC, "Failed Rules", "Rules with failures"),
        visual("tableQuality", "tableEx", 20, 96, 1240, 604, {"Values": [
            col(QC, "rule"), col(QC, "severity"), col(QC, "failures")]}, "Quality checks from the latest pipeline run"),
    ]),
}


def build_report() -> None:
    write(REPORT / "definition.pbir", {
        "$schema": f"{S}/item/report/definitionProperties/2.0.0/schema.json",
        "version": "4.0", "datasetReference": {"byPath": {"path": f"../{NAME}.SemanticModel"}}})
    write(REPORT / ".platform", {
        "$schema": f"{S}/gitIntegration/platformProperties/2.0.0/schema.json",
        "metadata": {"type": "Report", "displayName": NAME},
        "config": {"version": "2.0", "logicalId": gid("report")}})
    d = REPORT / "definition"
    write(d / "version.json", {"$schema": f"{S}/item/report/definition/versionMetadata/1.0.0/schema.json",
                               "version": "2.0.0"})
    theme = json.loads((ROOT / "theme.json").read_text())
    write(REPORT / "StaticResources" / "RegisteredResources" / f"{NAME}.json", theme)
    write(REPORT / "StaticResources" / "SharedResources" / "BaseThemes" / "CY24SU10.json",
          {"name": "CY24SU10", "dataColors": theme["dataColors"], "foreground": "#252423",
           "background": "#FFFFFF", "tableAccent": theme["tableAccent"]})
    write(d / "report.json", {
        "$schema": f"{S}/item/report/definition/report/1.0.0/schema.json",
        "themeCollection": {
            "baseTheme": {"name": "CY24SU10", "reportVersionAtImport": "5.61", "type": "SharedResources"},
            "customTheme": {"name": f"{NAME}.json", "reportVersionAtImport": "5.61",
                            "type": "RegisteredResources"}},
        "layoutOptimization": "None",
        "resourcePackages": [
            {"name": "SharedResources", "type": "SharedResources",
             "items": [{"name": "CY24SU10", "path": "BaseThemes/CY24SU10.json", "type": "BaseTheme"}]},
            {"name": "RegisteredResources", "type": "RegisteredResources",
             "items": [{"name": f"{NAME}.json", "path": f"{NAME}.json", "type": "CustomTheme"}]}],
        "settings": {"useStylableVisualContainerHeader": True, "exportDataMode": "AllowSummarized",
                     "defaultDrillFilterOtherVisuals": True, "allowChangeFilterTypes": True,
                     "useEnhancedTooltips": True, "useDefaultAggregateDisplayName": True},
    })
    write(d / "pages" / "pages.json", {"$schema": f"{S}/item/report/definition/pagesMetadata/1.0.0/schema.json",
                                       "pageOrder": list(PAGES), "activePageName": "market"})
    for page, (display, visuals) in PAGES.items():
        write(d / "pages" / page / "page.json", {
            "$schema": f"{S}/item/report/definition/page/1.0.0/schema.json",
            "name": page, "displayName": display, "displayOption": "FitToPage", "height": 720, "width": 1280})
        for i, (vname, body) in enumerate(visuals):
            body["position"]["z"] = i * 1000
            body["position"]["tabOrder"] = i * 1000
            write(d / "pages" / page / "visuals" / vname / "visual.json", body)


def main() -> None:
    for folder in (REPORT, MODEL):
        if folder.exists():
            shutil.rmtree(folder)
    build_model()
    build_report()
    write(ROOT / f"{NAME}.pbip", {
        "$schema": f"{S}/pbip/pbipProperties/1.0.0/schema.json",
        "version": "1.0",
        "artifacts": [{"report": {"path": f"{NAME}.Report"}}],
        "settings": {"enableAutoRecovery": True}})
    write(ROOT / ".gitignore", "**/.pbi/localSettings.json\n**/.pbi/cache.abf\n")
    print("Power BI project written to", ROOT / f"{NAME}.pbip")


if __name__ == "__main__":
    main()

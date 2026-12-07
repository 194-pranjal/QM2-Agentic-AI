"""Streamlit entry point for the e-commerce profitability dashboard."""

from html import escape
from math import ceil, isfinite
import re

import numpy as np
import pandas as pd
import plotly.graph_objects as go
import streamlit as st

from analysis import DIMENSIONS, MAX_UPLOAD_MB, Economics, filter_orders, rate, read_orders, seek_goal, segments


LEVERS = ("Recover markdown", "Prevent returns", "Cut delivery cost")
LEVER_HELP = (
    "Share of the recorded discount recovered on orders kept after the intervention.",
    "Share of baseline returned orders expected to be kept, with the same mix of orders.",
    "Share of baseline delivery spend saved across all orders.",
)
TEAL, NAVY, RED = "#0E766E", "#26436A", "#B3483C"


def money(value):
    if not isfinite(value):
        return "—"
    sign = "−" if value < 0 else ""
    return f"{sign}₹{abs(value):,.2f}"


def percent(value):
    return f"{value:.1%}" if isfinite(value) else "—"


def number(value, decimals=1):
    return f"{value:,.{decimals}f}" if isfinite(value) else "—"


def markdown_label(value):
    return re.sub(r"([\\`*_{}\[\]()#+.!<>|$])", r"\\\1", str(value)).replace("\n", " ")


def widget_key(name):
    return f"analysis_{st.session_state['upload_id']}_{name}"


def apply_filters(data):
    st.sidebar.header("Filters")
    st.sidebar.caption("Leave a segment blank to include all values.")
    choices = {}
    for field, label in DIMENSIONS.items():
        if field in data:
            choices[field] = st.sidebar.multiselect(
                label, sorted(data[field].unique()), key=widget_key(f"filter_{field}")
            )
    start = end = None
    if "Order_Date" in data and data["Order_Date"].notna().any():
        dates = data["Order_Date"].dropna()
        first, last = dates.min().date(), dates.max().date()
        if st.sidebar.checkbox("Filter by order date", key=widget_key("use_dates")):
            selected = st.sidebar.date_input(
                "Order date range", (first, last), first, last, key=widget_key("dates")
            )
            if len(selected) != 2:
                st.sidebar.info("Select an end date to apply the date range.")
            else:
                start, end = selected
    return filter_orders(data, choices, start, end)


def show_kpis(data, economy, baseline):
    first = (
        ("Gross sales", money(economy.gross), "List-value sales before discounts and refunds."),
        ("Recognized revenue", money(baseline["revenue"]), "Discounted sales after full refunds."),
        ("Contribution profit", money(baseline["profit"]), "Recognized revenue less direct costs."),
        ("Contribution margin", percent(baseline["margin"]), "Contribution profit divided by recognized revenue."),
    )
    ratings = data["rating"].count()
    delivery_count = data["on_time"].count()
    duration_count = data["delivery_hours"].count()
    second = (
        ("Return rate", percent(baseline["return_rate"]), f"{economy.returned:,} returned orders."),
        ("Customer rating", f'{number(data["rating"].mean(), 2)} / 5' if ratings else "—", f"{ratings:,} rated orders."),
        ("On-time delivery", percent(data["on_time"].mean()), f"{delivery_count:,} orders with both delivery times."),
        ("Avg. delivery time", f'{number(data["delivery_hours"].mean())} h' if duration_count else "—", f"{duration_count:,} orders with an actual delivery time."),
    )
    for row in (first, second):
        for col, (label, value, help_text) in zip(st.columns(4), row):
            col.metric(label, value, help=help_text, border=True)


def style_chart(figure, height=340):
    figure.update_layout(
        height=height, margin=dict(l=12, r=16, t=16, b=12),
        showlegend=False, hoverlabel=dict(namelength=-1),
    )
    return figure


def plot(figure, key):
    st.plotly_chart(figure, key=key, config={"displayModeBar": False})


def waterfall(economy):
    markdown = economy.kept_discount + economy.returned_discount
    return style_chart(go.Figure(go.Waterfall(
        x=["Gross sales", "Markdowns", "Refunds", "Product cost", "Delivery",
           "Return handling", "Contribution"],
        y=[economy.gross, -markdown, -economy.returned_revenue, -economy.product_cost,
           -economy.delivery_cost, -economy.handling_cost, 0],
        measure=["absolute", "relative", "relative", "relative", "relative", "relative", "total"],
        decreasing=dict(marker_color=RED), increasing=dict(marker_color=TEAL),
        totals=dict(marker_color=NAVY), connector=dict(line=dict(color="#8695A6")),
        hovertemplate="%{x}<br>₹%{y:,.2f}<extra></extra>",
    )).update_yaxes(tickprefix="₹"))


def show_insights(data, economy, profiles):
    markdown = economy.kept_discount + economy.returned_discount
    st.subheader("Management Insights")
    st.markdown(
        f"- **Pricing and returns.** Markdowns reduced gross sales by **{money(markdown)}** "
        f"({percent(rate(markdown, economy.gross))}). Refunds reversed another "
        f"**{money(economy.returned_revenue)}** of discounted sales."
    )
    costs = {
        "Product cost": economy.product_cost, "Delivery cost": economy.delivery_cost,
        "Return handling": economy.handling_cost,
    }
    largest = max(costs, key=costs.get)
    st.markdown(
        f"- **Direct costs.** {largest} was the largest direct expense at **{money(costs[largest])}** "
        f"({percent(rate(costs[largest], sum(costs.values())))} of direct costs). Returned orders "
        f"contributed **{money(data.loc[data['returned'], 'profit'].sum())}** after their direct costs."
    )
    candidates = [(table.index[0], name, table.iloc[0]) for name, table in profiles.items() if len(table) > 1]
    if candidates:
        name, dimension, row = min(candidates, key=lambda item: item[2]["profit"])
        finding = "posted the largest loss" if row["profit"] < 0 else "had the lowest total contribution"
        st.markdown(
            f"- **Segment to review.** {markdown_label(name)} ({DIMENSIONS[dimension].lower()}) "
            f"{finding} among the segments reviewed, with **{money(row['profit'])}** contribution on "
            f"**{row['orders']:,.0f}** orders and a **{percent(row['return_rate'])}** return rate. "
            "Compare order volume, markdowns and returns in Segments before choosing an intervention."
        )
    if "Return_Reason" in data:
        reasons = data.loc[data["returned"] & data["Return_Reason"].ne(""), "Return_Reason"].value_counts()
        if not reasons.empty:
            st.markdown(
                f"- **Return prevention.** {markdown_label(reasons.index[0])} was the most common "
                f"recorded reason ({reasons.iloc[0]:,} of {reasons.sum():,} returns with a reason). "
                "Start by reviewing whether those returns share a preventable issue."
            )
    eligible = data.loc[data["on_time"].notna()]
    on_time = eligible.loc[eligible["on_time"].eq(1)]
    late = eligible.loc[eligible["on_time"].eq(0)]
    if len(on_time) and len(late):
        st.markdown(
            f"- **Delivery.** Late orders had a **{percent(late['returned'].mean())}** return rate "
            f"across {len(late):,} orders, versus **{percent(on_time['returned'].mean())}** across "
            f"{len(on_time):,} on-time orders. This comparison is descriptive."
        )


def show_segments(profiles):
    if not profiles:
        st.info("Include a category, campaign, city, product or sales channel column to compare segments.")
        return
    dimension = st.selectbox(
        "Compare by", list(profiles), format_func=DIMENSIONS.get, key=widget_key("dimension")
    )
    table = profiles[dimension]
    left, right = st.columns(2)
    with left:
        st.subheader("Contribution by segment")
        if len(table) > 12:
            st.caption("Shows the six lowest and six highest contributors. The table includes every segment.")
        shown = pd.concat([table.head(6), table.tail(6)]) if len(table) > 12 else table
        chart = go.Figure(go.Bar(
            y=[escape(label) for label in shown.index], x=shown["profit"], orientation="h",
            marker_color=np.where(shown["profit"].lt(0), RED, TEAL),
            hovertemplate="%{y}<br>Contribution ₹%{x:,.2f}<extra></extra>",
        ))
        chart.update_yaxes(autorange="reversed")
        plot(style_chart(chart.update_xaxes(tickprefix="₹")), "segment_contribution")
    with right:
        st.subheader("Markdowns, returns and margin")
        st.caption("Larger points represent more orders. Segments need positive revenue for a margin.")
        compare = table.dropna(subset=["margin", "discount_rate"])
        if compare.empty:
            st.info("The selected segments have no revenue for a margin comparison.")
        else:
            if len(compare) > 80:
                compare = compare.nlargest(80, "orders")
                st.caption("Shows the 80 segments with the most orders.")
            scatter = go.Figure(go.Scatter(
                x=compare["discount_rate"], y=compare["margin"], mode="markers",
                text=[escape(label) for label in compare.index],
                customdata=compare[["orders", "return_rate"]].to_numpy(),
                marker=dict(
                    size=10 + 22 * np.sqrt(compare["orders"] / compare["orders"].max()),
                    color=compare["return_rate"], colorscale="Tealgrn", showscale=True,
                    colorbar=dict(title="Returns", tickformat=".0%"),
                ),
                hovertemplate="%{text}<br>Markdown %{x:.1%}<br>Margin %{y:.1%}"
                              "<br>%{customdata[0]:,.0f} orders<br>Returns %{customdata[1]:.1%}<extra></extra>",
            ))
            scatter.update_xaxes(title_text="Gross-weighted markdown", tickformat=".0%")
            scatter.update_yaxes(title_text="Contribution margin", tickformat=".0%")
            plot(style_chart(scatter), "segment_margin")
    shown_columns = {
        "orders": "Orders", "gross": "Gross sales", "revenue": "Revenue", "profit": "Contribution",
        "margin": "Margin", "discount_rate": "Markdown", "return_rate": "Returns",
        "refund": "Refunds", "rating": "Rating / 5", "on_time": "On time",
    }
    configs = {
        name: st.column_config.NumberColumn(format="percent")
        for name in ("Margin", "Markdown", "Returns", "On time")
    }
    configs.update({
        name: st.column_config.NumberColumn(format="₹ %.2f")
        for name in ("Gross sales", "Revenue", "Contribution", "Refunds")
    })
    st.dataframe(
        table[list(shown_columns)].rename(columns=shown_columns).reset_index(names=DIMENSIONS[dimension]),
        hide_index=True, column_config=configs,
    )


def show_comparison(baseline, estimate, label="Scenario"):
    measures = [
        ("Recognized revenue", "revenue", money), ("Delivery cost", "delivery", money),
        ("Return-handling cost", "handling", money), ("Contribution profit", "profit", money),
        ("Contribution margin", "margin", percent), ("Expected returns", "returns", number),
        ("Return rate", "return_rate", percent),
    ]
    rows = []
    for title, key, formatter in measures:
        actual, projected = baseline[key], estimate[key]
        delta = projected - actual
        change = (
            f"{delta * 100:+.2f} pp" if formatter == percent and isfinite(delta)
            else formatter(delta)
        )
        rows.append({"Measure": title, "Historical": formatter(actual), label: formatter(projected), "Change": change})
    st.table(pd.DataFrame(rows).set_index("Measure"))


def show_scenario(economy, baseline):
    st.subheader("Compare an intervention with the historical baseline")
    st.caption("Adjust the levers for the filtered orders. Results are hypothetical estimates.")
    changes = [
        col.slider(label, 0, 100, 0, format="%d%%", help=help_text, key=widget_key(f"lever_{index}")) / 100
        for index, (col, label, help_text) in enumerate(zip(st.columns(3), LEVERS, LEVER_HELP))
    ]
    show_comparison(baseline, economy.estimate(*changes))
    with st.expander("Scenario assumptions"):
        st.write(
            "Order volume, order mix and product costs are fixed. Prevented returns are a proportional "
            "sample of baseline returns. They restore discounted sales and save handling costs. The "
            "pricing lever applies to historical kept orders and newly kept orders. Delivery savings "
            "apply once to all delivery spend. The model excludes demand response, implementation "
            "costs, recovered inventory value and effects on service quality. Test assumptions with "
            "a pilot before using the estimates to make a decision."
        )
    st.subheader("Prioritize a pilot")
    pilots = [
        ("Tighten promotional discounts", "Check conversion and contribution in a holdout group."),
        ("Prevent avoidable returns", "Review return causes and pilot a fix for one high-return segment."),
        ("Lower delivery cost", "Test routing or carrier changes and monitor on-time delivery."),
    ]
    options = []
    for index, (action, test) in enumerate(pilots):
        value = economy.estimate(*(0.1 if index == lever else 0 for lever in range(3)))["profit"]
        options.append((value - baseline["profit"], action, test))
    st.caption("Ranked by modeled contribution lift at the same illustrative 10% change per lever. Actual effort can vary.")
    st.table(pd.DataFrame([
        {"Intervention": action, "Estimated profit lift": money(lift), "Pilot check": test}
        for lift, action, test in sorted(options, reverse=True)
    ]).set_index("Intervention"))


def show_goal(economy, baseline):
    st.subheader("Find a path to a target")
    st.caption("Set a target and intervention caps. The search increases each lever by the same share of its cap.")
    metric = st.radio("Target measure", ["Contribution profit", "Contribution margin"],
                      horizontal=True, key=widget_key("goal_metric"))
    is_margin = metric == "Contribution margin"
    if is_margin:
        target = st.number_input(
            "Target contribution margin (%)", max_value=100.0, value=20.0, step=0.5,
            key=widget_key("margin_target"),
        ) / 100
    else:
        target = st.number_input(
            "Target contribution profit (INR)", value=round(float(baseline["profit"] + economy.gross * 0.02), 2),
            step=1000.0, key=widget_key("profit_target"),
        )
    limits = tuple(
        col.slider(f"{label} cap", 0, 100, default, format="%d%%", help=help_text,
                   key=widget_key(f"limit_{index}")) / 100
        for index, (col, label, default, help_text) in enumerate(zip(st.columns(3), LEVERS, (25, 40, 30), LEVER_HELP))
    )
    measure = "margin" if is_margin else "profit"
    try:
        status, changes, maximum = seek_goal(economy, measure, target, limits)
    except ValueError as error:
        st.error(str(error))
        return
    display = percent if is_margin else money
    if status == "unattainable":
        if isfinite(maximum):
            st.warning(f"The target is unattainable within these caps. The model maximum is {display(maximum)}.")
        else:
            st.warning("The margin target is unattainable within these caps. Revenue stays at zero.")
    elif status == "not_found":
        st.warning("The search did not find a combination that meets the target at the model's numerical precision.")
    elif status == "baseline":
        st.success("The historical baseline already meets this target.")
    else:
        rounded = tuple(min(cap, ceil(value * 10_000) / 10_000) for cap, value in zip(limits, changes))
        result = economy.estimate(*rounded)
        st.success(f"Estimated {metric.lower()} of {display(result[measure])} meets the target.")
        for col, label, value in zip(st.columns(3), LEVERS, rounded):
            col.metric(label, f"{value:.2%}", border=True)
        show_comparison(baseline, result, "Goal plan")
    st.caption(
        "Within this fixed-volume model, more intervention can only raise revenue or reduce costs. "
        "Using every cap therefore yields the upper bound for profit and margin. The suggested plan "
        "is one modeled combination. It does not estimate feasibility, implementation cost or demand response."
    )


def show_definitions(data, notes):
    with st.expander("Metric definitions and data quality"):
        st.markdown(
            "- **Gross sales** are the sum of `Gross_Sales_INR` before discounts. **Booked sales** "
            "are `Net_Sales_INR` after discounts, before returns. Markdowns equal gross less booked "
            "sales. The rounded percentage field is informational.\n"
            "- **Refunds** reverse booked sales for every returned order. **Recognized revenue** "
            "equals booked sales less refunds.\n"
            "- **Contribution profit** equals recognized revenue less units × unit cost, delivery "
            "cost and return handling cost. Returned orders retain their product and delivery costs. "
            "Tax, overhead and expenses outside these fields are excluded.\n"
            "- **Contribution margin** equals contribution profit divided by recognized revenue. "
            "It is undefined when recognized revenue is zero. Rates use the filtered orders. "
            "Return rate is returned orders divided by orders.\n"
            "- **Customer rating** averages valid ratings on a 1–5 scale. **On-time delivery** "
            "counts actual hours at or below promised hours among orders with both readings. "
            "**Avg. delivery time** averages valid actual hours."
        )
        if "Contribution_Profit_INR" in data:
            known = data["Contribution_Profit_INR"].notna()
            if known.any():
                difference = (data.loc[known, "profit"] - data.loc[known, "Contribution_Profit_INR"]).abs()
                st.write(
                    f"Reconciliation of the filtered orders matched {difference.le(0.010000001).sum():,} "
                    f"of {len(difference):,} reported contributions within ₹0.01 per order. "
                    "The dashboard uses the recomputed contribution."
                )
        for note in notes:
            st.write(note)


def main():
    st.set_page_config(page_title="Profitability review", page_icon="📊", layout="wide")
    st.title("E-commerce profitability review")
    st.caption("Trace contribution profit, compare segments and test interventions.")
    uploaded = st.sidebar.file_uploader(
        "Upload orders CSV", type="csv", max_upload_size=MAX_UPLOAD_MB,
        help="Use a UTF-8 CSV with one row per order. Any CSV filename is accepted.",
    )
    st.sidebar.caption("Public classroom app. Please avoid uploading confidential or personal data.")
    upload_id = uploaded.file_id if uploaded is not None else None
    if st.session_state.get("upload_id") != upload_id:
        for key in list(st.session_state):
            if key.startswith("analysis_"):
                del st.session_state[key]
        st.session_state["upload_id"] = upload_id
    if uploaded is None:
        st.info("Upload an orders CSV in the sidebar to start your profitability review.")
        return
    try:
        data, notes = read_orders(uploaded.getvalue())
    except ValueError as error:
        st.error(str(error))
        return
    filtered = apply_filters(data)
    st.sidebar.caption(f"{len(filtered):,} of {len(data):,} valid orders in view")
    if filtered.empty:
        st.warning("No orders match these filters. Clear or widen a filter to continue.")
        return

    economy = Economics.from_orders(filtered)
    baseline = economy.estimate()
    profiles = {field: segments(filtered, field) for field in DIMENSIONS if field in filtered}
    overview, segment_tab, scenarios, goals = st.tabs(["Overview", "Segments", "What-if", "Goal seeker"])
    with overview:
        show_kpis(filtered, economy, baseline)
        st.subheader("From gross sales to contribution")
        st.caption(f"{len(filtered):,} orders · {filtered['Units'].sum():,.0f} units · INR")
        plot(waterfall(economy), "contribution_bridge")
        show_insights(filtered, economy, profiles)
        show_definitions(filtered, notes)
    with segment_tab:
        show_segments(profiles)
    with scenarios:
        show_scenario(economy, baseline)
    with goals:
        show_goal(economy, baseline)


if __name__ == "__main__":
    main()

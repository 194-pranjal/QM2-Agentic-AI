"""CSV validation and contribution economics for a single upload."""

import csv
from dataclasses import dataclass
from io import BytesIO, TextIOWrapper
from math import isfinite

import numpy as np
import pandas as pd


DIMENSIONS = {
    "Category": "Category",
    "Campaign": "Campaign",
    "City": "City",
    "Product": "Product",
    "Sales_Channel": "Sales channel",
}
AMOUNTS = (
    "Units", "Gross_Sales_INR", "Net_Sales_INR", "Unit_Cost_INR",
    "Delivery_Cost_INR", "Return_Handling_Cost_INR",
)
OPTIONAL_NUMBERS = {
    "Customer_Rating": (1, 5),
    "Promised_Delivery_Hours": (0, np.inf),
    "Actual_Delivery_Hours": (0, np.inf),
    "Contribution_Profit_INR": (-np.inf, np.inf),
}
RETURN_CODES = {
    "yes": True, "true": True, "1": True, "no": False, "false": False, "0": False,
}
MAX_UPLOAD_MB = 20
COSTS = ["product_cost", "delivery_cost", "handling_cost"]


def read_orders(contents: bytes) -> tuple[pd.DataFrame, list[str]]:
    if len(contents) > MAX_UPLOAD_MB * 1024**2:
        raise ValueError(f"Upload a CSV of at most {MAX_UPLOAD_MB} MB.")
    try:
        with TextIOWrapper(BytesIO(contents), encoding="utf-8-sig", newline="") as stream:
            reader = csv.reader(stream, strict=True)
            header = [name.strip() for name in next(reader, [])]
            if not header:
                raise ValueError("The CSV is empty. Include a header and at least one order.")
            if "" in header or len(header) != len(set(header)):
                raise ValueError("Every CSV column must have a unique, nonempty name.")
            missing = [name for name in (*AMOUNTS, "Returned") if name not in header]
            if missing:
                raise ValueError("Missing required columns: " + ", ".join(missing) + ".")
            rows = []
            for row in reader:
                if not row:
                    continue
                if len(row) != len(header):
                    raise ValueError(
                        f"CSV row ending at line {reader.line_num:,} has the wrong number of fields."
                    )
                rows.append([value.strip() for value in row])
    except (UnicodeError, csv.Error):
        raise ValueError("The file could not be read as a valid UTF-8, comma-separated CSV.") from None
    if not rows:
        raise ValueError("The CSV has a header but contains no orders.")

    data = pd.DataFrame(rows, columns=header)
    unique = data.drop_duplicates()
    notes = []
    if len(unique) < len(data):
        notes.append(f"Removed {len(data) - len(unique):,} identical rows.")
    keep = (*AMOUNTS, "Returned", "Order_ID", "Order_Date", "Return_Reason", *DIMENSIONS, *OPTIONAL_NUMBERS)
    data = unique.loc[:, [name for name in keep if name in unique]].copy()
    if "Order_ID" in data:
        ids = data["Order_ID"]
        if ids[ids.ne("")].duplicated().any():
            raise ValueError("Some order IDs have conflicting rows. Provide one row per order.")
        if ids.eq("").any():
            notes.append("Blank order IDs could not be checked for uniqueness.")

    for field in AMOUNTS:
        numbers = pd.to_numeric(data[field], errors="coerce").astype(float)
        invalid = ~np.isfinite(numbers) | numbers.lt(0)
        if field == "Units":
            invalid |= numbers.lt(1) | numbers.ne(numbers.round())
        if invalid.any():
            rule = "positive whole numbers" if field == "Units" else "finite, nonnegative numbers"
            raise ValueError(f"{field} needs {rule}. Invalid rows: {invalid.sum():,}.")
        data[field] = numbers
    if data["Net_Sales_INR"].gt(data["Gross_Sales_INR"]).any():
        raise ValueError("Net_Sales_INR cannot exceed Gross_Sales_INR.")

    returned = data["Returned"].str.casefold().map(RETURN_CODES)
    if returned.isna().any():
        raise ValueError("Returned must contain Yes/No, True/False, or 1/0 for each order.")
    data["returned"] = returned.astype(bool)
    if (data["Return_Handling_Cost_INR"].gt(0) & ~data["returned"]).any():
        raise ValueError("Return_Handling_Cost_INR must be zero on orders marked as kept.")

    for field, (lower, upper) in OPTIONAL_NUMBERS.items():
        if field not in data:
            continue
        raw = data[field]
        numbers = pd.to_numeric(raw, errors="coerce").astype(float)
        valid = np.isfinite(numbers) & numbers.between(lower, upper)
        invalid_count = (raw.ne("") & ~valid).sum()
        if invalid_count:
            notes.append(f"Excluded {invalid_count:,} invalid {field} values from its metric.")
        data[field] = numbers.where(valid)
    if "Order_Date" in data:
        raw = data["Order_Date"]
        dates = pd.to_datetime(raw.where(raw.str.fullmatch(r"\d{4}-\d{2}-\d{2}")),
                               format="%Y-%m-%d", errors="coerce")
        if dates.isna().any():
            notes.append(
                f"{dates.isna().sum():,} missing or invalid order dates. Those orders remain "
                "in the totals unless a date filter is applied."
            )
        data["Order_Date"] = dates
    for field in DIMENSIONS.keys() & data.columns:
        data[field] = data[field].replace("", "(Unspecified)")

    data["gross"] = data["Gross_Sales_INR"]
    data["booked"] = data["Net_Sales_INR"]
    data["discount"] = data["gross"] - data["booked"]
    data["refund"] = data["booked"].where(data["returned"], 0.0)
    data["revenue"] = data["booked"] - data["refund"]
    with np.errstate(over="ignore", invalid="ignore"):
        data["product_cost"] = data["Units"] * data["Unit_Cost_INR"]
        data["delivery_cost"] = data["Delivery_Cost_INR"]
        data["handling_cost"] = data["Return_Handling_Cost_INR"]
        data["profit"] = data["revenue"] - data[COSTS].sum(axis=1)
        bounded_total = data[["gross", "Units", *COSTS]].sum().sum()
    if not isfinite(bounded_total):
        raise ValueError("The sales, units or costs are too large to total safely.")

    data["rating"] = data.get("Customer_Rating", np.nan)
    data["on_time"] = np.nan
    data["delivery_hours"] = data.get("Actual_Delivery_Hours", np.nan)
    if {"Promised_Delivery_Hours", "Actual_Delivery_Hours"} <= set(data.columns):
        actual, promised = data["Actual_Delivery_Hours"], data["Promised_Delivery_Hours"]
        data["on_time"] = actual.le(promised).astype(float).where(actual.notna() & promised.notna())
    return data, notes


def rate(numerator: float, denominator: float) -> float:
    return numerator / denominator if denominator > 0 else float("nan")


def filter_orders(data, choices, start=None, end=None):
    keep = pd.Series(True, index=data.index)
    for field, selected in choices.items():
        if selected:
            keep &= data[field].isin(selected)
    if start is not None:
        keep &= data["Order_Date"].between(pd.Timestamp(start), pd.Timestamp(end))
    return data.loc[keep]


def segments(data, dimension):
    grouped = data.groupby(dimension, sort=False).agg(
        orders=("profit", "size"), gross=("gross", "sum"),
        revenue=("revenue", "sum"), profit=("profit", "sum"), discount=("discount", "sum"),
        return_rate=("returned", "mean"), refund=("refund", "sum"),
        on_time=("on_time", "mean"), rating=("rating", "mean"),
    )
    grouped["margin"] = grouped["profit"].div(grouped["revenue"].where(grouped["revenue"].gt(0)))
    grouped["discount_rate"] = grouped["discount"].div(grouped["gross"].where(grouped["gross"].gt(0)))
    return grouped.sort_values("profit")


@dataclass(frozen=True)
class Economics:
    orders: int
    gross: float
    booked: float
    returned: int
    kept_revenue: float
    returned_revenue: float
    kept_discount: float
    returned_discount: float
    product_cost: float
    delivery_cost: float
    handling_cost: float

    @classmethod
    def from_orders(cls, data):
        returned = data.loc[data["returned"]]
        kept = data.loc[~data["returned"]]
        return cls(
            len(data), data["gross"].sum(), data["booked"].sum(), len(returned),
            kept["booked"].sum(), returned["booked"].sum(), kept["discount"].sum(),
            returned["discount"].sum(), data["product_cost"].sum(), data["delivery_cost"].sum(),
            data["handling_cost"].sum(),
        )

    def estimate(self, discount_recovery=0.0, return_prevention=0.0, delivery_savings=0.0):
        if not all(0 <= change <= 1 for change in (discount_recovery, return_prevention, delivery_savings)):
            raise ValueError("Each intervention must be between 0% and 100%.")
        revenue = (
            self.kept_revenue + discount_recovery * self.kept_discount
            + return_prevention * (self.returned_revenue + discount_recovery * self.returned_discount)
        )
        delivery = self.delivery_cost * (1 - delivery_savings)
        handling = self.handling_cost * (1 - return_prevention)
        profit = revenue - (self.product_cost + delivery + handling)
        remaining_returns = self.returned * (1 - return_prevention)
        return {
            "revenue": revenue, "delivery": delivery, "handling": handling, "profit": profit,
            "margin": rate(profit, revenue), "returns": remaining_returns,
            "return_rate": rate(remaining_returns, self.orders),
        }


def seek_goal(economics, metric, target, limits):
    """Find the first point meeting the target along a scaled share of all three caps."""
    if metric not in {"profit", "margin"} or not isfinite(target) or (metric == "margin" and target > 1):
        raise ValueError("Enter a finite target. Contribution margin cannot exceed 100%.")
    maximum = economics.estimate(*limits)[metric]
    if maximum >= target:
        baseline = economics.estimate()[metric]
        if baseline >= target:
            return "baseline", (0.0, 0.0, 0.0), maximum
        low, high = 0.0, 1.0
        for _ in range(60):
            mid = (low + high) / 2
            result = economics.estimate(*(mid * cap for cap in limits))[metric]
            if result >= target:
                high = mid
            else:
                low = mid
        changes = tuple(high * cap for cap in limits)
        if economics.estimate(*changes)[metric] >= target:
            return "found", changes, maximum
        return "not_found", None, maximum
    return "unattainable", None, maximum

# E-commerce profitability review

A Streamlit dashboard for investigating contribution profit, comparing order segments and estimating the effects of pricing and operational changes.

## Run locally

Use Python **3.12**. Create a virtual environment if this checkout does not already have one. Run these commands from the project root on Windows.

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m streamlit run app.py --server.address 127.0.0.1
```

Use these commands from the project root on macOS or Linux.

```bash
python3.12 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
.venv/bin/python -m streamlit run app.py --server.address 127.0.0.1
```

Open [the local dashboard](http://127.0.0.1:8501) and upload a compatible CSV in the sidebar. The app starts without a dataset. It needs no API keys or external services. Uploads are processed in the current Streamlit session's memory, up to 20 MB per file. Avoid uploading personal or confidential data to a public instance.

## CSV format

Use a UTF-8, comma-separated file with a header and one row per order. Extra columns are accepted. The filename can be any name ending in `.csv`.

| Required field | Meaning |
| --- | --- |
| `Units` | Positive whole number of units on the order |
| `Gross_Sales_INR` | Order total before discounts and returns |
| `Net_Sales_INR` | Order total after discounts, before returns |
| `Unit_Cost_INR` | Product cost per unit |
| `Delivery_Cost_INR` | Delivery cost for the order |
| `Return_Handling_Cost_INR` | Return processing cost for the order, zero for kept orders |
| `Returned` | Full-order return flag, using Yes/No, True/False or 1/0 |

Include `Category`, `Campaign`, `City`, `Product` and `Sales_Channel` to enable the corresponding filters and comparisons. `Order_Date` accepts YYYY-MM-DD. `Customer_Rating` accepts ratings from 1 to 5. `Actual_Delivery_Hours` enables average delivery time and, together with `Promised_Delivery_Hours`, enables on-time delivery. `Return_Reason` supports return diagnostics. `Order_ID` enables checks for conflicting rows. If `Contribution_Profit_INR` is present, the app reconciles that value against its calculations. Exact duplicate rows are removed. Missing or invalid optional measures are excluded from their own denominators.

## Financial model

Gross sales less the recorded markdown equals booked sales. Refunding the booked amount on returned orders gives recognized revenue. Contribution equals recognized revenue less product cost (units × unit cost), delivery cost and return handling cost. The model charges product and delivery costs on returned orders. Contribution margin is contribution divided by recognized revenue and is undefined at zero revenue. The difference between recorded gross and booked sales is used in place of a rounded discount percentage.

The What-if tab holds volume, product costs and order mix fixed. It models recovery of a share of recorded markdowns, prevention of a share of baseline returns and reduction of delivery spend. Prevented returns restore revenue and avoid handling costs. The combined scenario also recovers markdowns on newly kept orders. Estimated return counts can be fractional. The model excludes demand changes, implementation expense and inventory recovery.

Goal seeker starts with the historical baseline. It proves model infeasibility if using every cap still falls short. Otherwise it searches for a plan using the same proportion of each cap. The caps are user inputs and need to reflect feasible pilot limits. Historical relationships describe the uploaded orders and cannot establish what caused those outcomes.

## Run the tests

On Windows, run `.\.venv\Scripts\python.exe -m unittest discover -s tests` from the repository root. On macOS or Linux, use `.venv/bin/python` with the same arguments. Fixtures are generated in memory for calculation and Streamlit interaction tests.

## Deploy to Streamlit Community Cloud

Once the code is approved for publication, publish the Python source, `requirements.txt`, `.streamlit/config.toml`, `.gitignore` and this README to GitHub. Keep datasets, virtual environments and secrets local. In Streamlit Community Cloud, create an app from the repository, select the published branch, set the entry point to `app.py` and select Python **3.12** in Advanced settings. The deployment uses the dependencies in `requirements.txt`. Open the deployed app and verify the upload prompt and dashboard using a compatible, nonconfidential CSV. [Streamlit deployment guide](https://docs.streamlit.io/deploy/streamlit-community-cloud/deploy-your-app/deploy)

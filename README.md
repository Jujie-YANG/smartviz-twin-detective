# SmartViz Twin Detective

**Always-on building investigator** — rule-based telemetry scanning (Sentinel), verification (Skeptic), and interactive evidence in Streamlit. Includes natural-language **Ask SmartViz** and **Explore by floor** treemaps.

## Features

- **Twin Detective** — Top prioritized incidents (after-hours occupancy, CO₂, comfort, battery) with charts and drill-down.
- **Ask SmartViz** — NL queries (requires `OPENAI_API_KEY`).
- **Explore by floor** — Building → floor → room treemap.

## Requirements

- Python 3.9+
- See `requirements.txt`

```bash
python3 -m pip install -r requirements.txt
```

## Data setup

1. Add `data.csv` (hierarchy) and `data2.csv` (telemetry) under `./data/`.
2. Generate prepared files:

```bash
python3 data_prep/prepare_dataset.py
```

Or use `./data_prep/prepare_dataset.sh` (uses `./data` or `SMARTVIZ_DATA_DIR`).

3. Run the app (loads `./data/demo_metrics_filtered.csv` + `./data/spaces_dim.csv` when present):

```bash
python3 -m streamlit run app/streamlit_app.py
```

Override data location:

```bash
export SMARTVIZ_DATA_DIR=/absolute/path/to/folder/with/csvs
python3 -m streamlit run app/streamlit_app.py
```

## Repository layout

```
app/                 # Streamlit app, agents, Twin Detective module
data/                # CSVs (large files gitignored — see data/README.md)
data_prep/           # Scripts to build prepared datasets
requirements.txt
```

## License

Use and modify per your team / course policy; attribute original SmartViz authors where applicable.

## Track

**Always-On Agents** — Twin Detective demo: Sentinel + Skeptic, no ML training required for detection rules.

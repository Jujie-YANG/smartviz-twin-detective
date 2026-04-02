# SmartViz Twin Detective
**Turn noisy telemetry into verified, actionable incidents.**

Twin Detective is a **reliability and verification layer** for building telemetry. It detects suspicious signals, verifies them with evidence, and surfaces only **trusted incidents** — reducing false positives in real-world building operations.

---

## 🔍 The Problem
Buildings generate massive amounts of telemetry (CO₂, temperature, occupancy), but **not every anomaly is worth acting on.** Most systems surface raw signals as soon as they cross a threshold. This floods operators with noise, dashboard fatigue, and false positives.

---

## 🧠 Our Approach
We solve this by introducing a **two-stage verification pipeline**:

### 1. Sentinel (Candidate Detection)
- Continuously scans building telemetry data.
- Proposes candidate incidents (e.g., CO₂ spikes, after-hours usage, battery drain).

### 2. Skeptic (Quality Gate & Verification)
- Applies strict quality gates before surfacing anything to the user.
- Checks for **persistence over time** (is it a spike or a trend?).
- Compares against **baselines** (is this normal for working hours?).
- Performs cross-signal validation.

> **Only verified incidents pass the gate and are shown to the user.**

---

## ⚙️ Key Features

### 🕵️ Twin Detective (The Core Workflow)
- **Verified Incidents:** Prioritized list of anomalies that have passed the Skeptic gate.
- **Evidence-Backed:** Every incident includes confidence scoring, plain-English explanations, and recommended actions.
- **Visual Proof:** Includes interactive charts and raw hourly samples to prove *why* the incident was flagged.

### 💬 Ask SmartViz
- Natural language interface for follow-up investigations.
- Queries telemetry via an LLM + SQL pipeline.
- *(Requires `OPENAI_API_KEY`)*

### 🗺️ Explore by Floor
- Interactive treemap visualization (Building → Floor → Room).
- Understand spatial metric distribution and see if an incident is localized or systemic.

---

## 🧩 Why This Matters
**We are not building a dashboard. We are building a verification layer.**

Instead of flooding users with raw anomalies, we filter noise, validate signals, and surface only actionable insights. In real-world operations, false positives are more expensive than missing signals.

---

## 🏗️ Tech Stack
- **UI:** Streamlit
- **Query Engine:** DuckDB
- **Data Processing:** Pandas
- **Visualization:** Plotly
- **NL Interface:** OpenAI

---

## ▶️ Getting Started

### 1. Install Dependencies
```bash
python3 -m pip install -r requirements.txt
```

### 2. Prepare Data
Place your raw data files under `./data/`:
- `data.csv` (hierarchy)
- `data2.csv` (telemetry)

Then run the preparation script:
```bash
python3 data_prep/prepare_dataset.py
```

### 3. Run the App
```bash
python3 -m streamlit run app/streamlit_app.py
```

*(Optional) Override data location:*
```bash
export SMARTVIZ_DATA_DIR=/absolute/path/to/folder/with/csvs
python3 -m streamlit run app/streamlit_app.py
```

---

## 📁 Repository Structure
```text
app/                 # Streamlit UI, Twin Detective logic, and agents
data/                # Raw and prepared CSVs (gitignored)
data_prep/           # Scripts to build and filter datasets
requirements.txt     # Python dependencies
```

---

## 🏆 Hackathon Track: Review + QA
Twin Detective acts as a **reliability and verification system** for operational telemetry. Just as code review gates bad code, Twin Detective gates bad alerts: Sentinel proposes incidents, Skeptic validates them with evidence, and only trusted results pass the quality gate to the user.

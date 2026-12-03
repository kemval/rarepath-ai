# 🏥 RarePath AI - Rare Disease Diagnostic Assistant
# Demo: https://rarepath-ai.streamlit.app/

[![Python 3.10+](https://img.shields.io/badge/python-3.10+-blue.svg)](https://www.python.org/downloads/)
[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](LICENSE)
[![Streamlit](https://img.shields.io/badge/Streamlit-1.68+-FF4B4B.svg)](https://streamlit.io)

A multi-agent AI system that helps patients with undiagnosed conditions navigate their diagnostic journey by aggregating symptoms, searching medical literature, finding specialists, and connecting with clinical trials.

> **Kaggle AI Agents Capstone Project**  
> **Track:** Agents for Good (Healthcare)  
> **Focus:** Reducing diagnostic delays for rare disease patients

## 🎯 Problem Statement

Patients with rare diseases face an average **diagnostic odyssey of 5-7 years**, seeing multiple doctors before receiving a correct diagnosis. This delay causes:
- Inappropriate treatments
- Progression of untreated conditions
- Emotional and financial burden
- Missed opportunities for clinical trials

## 💡 Solution

RarePath AI is an agentic system that:
1. **Aggregates symptoms** and asks follow-up questions about what is missing
2. **Searches medical literature** for matching rare conditions
3. **Finds specialists** who treat suspected conditions
4. **Matches clinical trials** for research participation
5. **Generates physician-ready reports** with cited PubMed articles, downloadable as Markdown

## 🏗️ Architecture

### Flow

```
patient description
  → Symptom Aggregator      structured profile + follow-up questions
  → (patient answers, optional)
  → Literature Search       PubMed queries in parallel → conditions citing PMIDs
  → in parallel:
      Trial Matcher         ClinicalTrials.gov, recruiting, near the patient first
      Specialist Finder     which specialist to see + real study sites near the patient
      Community Connector   patient organizations, keeping only those whose website exists
  → History Compiler        summary, next steps, questions for the doctor
  → Report                  shown in Streamlit / CLI, exportable as Markdown
```

The **orchestrator** (`agents/orchestrator.py`) runs this flow. Only the symptom step is mandatory: if any later search fails, the report is still produced and says which part is missing.

### Tools & APIs
- **PubMed/NCBI E-utilities**: medical literature search (requests spaced to respect NCBI's per-IP limit)
- **ClinicalTrials.gov API v2**: recruiting trials by condition and location, and centers with studies on the condition
- **Link checking**: organizations suggested by Gemini are kept only if their website answers, which filters out invented ones
- **Gemini** (`gemini-3.8-flash` by default, set `GEMINI_MODEL` to change it): every agent, with structured JSON output validated by Pydantic (`models.py`)

### Key Features
✅ Agents run in parallel where they are independent, with real progress updates
✅ Conditions only cite PubMed articles that were actually retrieved
✅ Retries with backoff on rate limits and server errors
✅ Per-session isolation and usage limits in the web app
✅ Offline test suite and an evaluation set with known diagnoses
✅ Web UI (Streamlit) and CLI

## 🚀 Quick Start

### Prerequisites
- Python 3.10+
- Gemini API key from [Google AI Studio](https://aistudio.google.com/app/apikey)
- NCBI API key (optional but recommended)

### Installation

```bash
# Clone repository
git clone https://github.com/yourusername/rarepath-ai.git
cd rarepath-ai

# Create virtual environment
python -m venv venv
source venv/bin/activate  # On Windows: venv\Scripts\activate

# Install dependencies
pip install -r requirements.txt

# Set up environment variables
cp .env.example .env
# Edit .env and add your GEMINI_API_KEY
```

### Run Locally

```bash
# Run Streamlit web interface
streamlit run app_streamlit.py

# The app will open at http://localhost:8501

# Or use the command line
python cli.py                        # describe your symptoms and answer follow-up questions
python cli.py --demo                 # run the built-in example case
python cli.py --markdown report.md   # also save the report as Markdown
```

## 🌐 Deployment

See [DEPLOYMENT.md](DEPLOYMENT.md) for detailed deployment instructions including:
- Streamlit Cloud (recommended - free and easy)
- Google Cloud Run
- Other cloud platforms

## 🧪 Testing

The test suite runs offline: Gemini, PubMed and ClinicalTrials.gov are replaced by fakes, so no API key or quota is needed.

```bash
pip install -r requirements-dev.txt
pytest
```

## 📊 Evaluation

`evaluation/cases.json` holds 12 patient descriptions written in plain language, each with a known rare diagnosis (Ehlers-Danlos, POTS, Marfan, myasthenia gravis, Wilson disease, Fabry, HHT, acute intermittent porphyria, Gaucher, MCAS, hereditary angioedema and familial Mediterranean fever). The descriptions never name the diagnosis. These cases are fictional and illustrative; they have not been reviewed by clinicians.

The evaluation runs the full journey on each case against the real APIs and reports:

- **Top-1 / Top-3 / Top-5 accuracy**: the correct condition appears at that rank or better
- **Citation rate**: the correct condition is backed by a retrieved PubMed article
- **Specialist match**: the specialist section mentions an expected specialty
- **Failed searches** and **mean time per case**

Failed runs count as misses. Conditions are matched against each case's accepted names, whole words only.

```bash
python -m evaluation.run_evaluation                # all cases (~13 Gemini calls each)
python -m evaluation.run_evaluation --cases eds pots
```

Results are printed and saved, with every suggested condition, to `evaluation_reports/`.

### Results

No results are published yet: run the evaluation with your own API key and record the model and date with the numbers. Earlier versions of this README listed accuracy, latency and success figures that were not backed by a reproducible run, so they were removed.

### Limitations
- A small, synthetic case set: a useful check for regressions, not a measure of clinical accuracy
- Results depend on the quality and detail of the patient's description
- Gemini output varies between runs and models, so compare runs made with the same model
- Specialist centers are study sites from ClinicalTrials.gov, not a full directory of doctors; organizations come from Gemini's knowledge, so newer or local groups may be missing
- This is not a diagnostic tool; see the disclaimer below

## 🤝 Contributing

Contributions are welcome! Please feel free to submit a Pull Request. For major changes, please open an issue first to discuss what you would like to change.

See [CONTRIBUTING.md](CONTRIBUTING.md) for detailed guidelines.

## ⚠️ Disclaimer

RarePath AI is a research tool and **NOT a substitute for professional medical advice, diagnosis, or treatment**. Always consult qualified healthcare providers for medical decisions.

## 📄 License

MIT License - See [LICENSE](LICENSE) file for details.

## 🙏 Acknowledgments

Built with:
- [Google Gemini](https://deepmind.google/technologies/gemini/)
- [Streamlit](https://streamlit.io)
- [PubMed E-utilities](https://www.ncbi.nlm.nih.gov/books/NBK25501/)
- [ClinicalTrials.gov API](https://clinicaltrials.gov/api/gui)

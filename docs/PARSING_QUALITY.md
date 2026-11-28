# Parsing quality

Parser: `rules-v1` (rules and dictionary matching; no LLM, no key).
Regenerate with `make parse && uv run python -m pipeline.quality_report`.

## Coverage

| | Count | Share |
|---|---:|---:|
| Trials in the snapshot | 3,817 | |
| Trials with at least one criterion | 3,816 | 100.0% |
| Atomic criteria | 100,524 | |
| Linked to a concept | 48,748 | 48.5% |
| Number thresholds | 10,049 | 10.0% |
| Can be judged (linked or a threshold) | 58,797 | 58.5% |

## By kind and category

| | Count |
|---|---:|
| EXCLUSION | 47,652 |
| INCLUSION | 52,872 |
| biomarker | 4,478 |
| comorbidity | 18,106 |
| condition | 8,484 |
| lab | 7,428 |
| other | 41,727 |
| performance_status | 2,621 |
| pregnancy | 3,717 |
| prior_therapy | 13,963 |

## How sure the parser is

The matcher only calls a criterion VIOLATED on a plain statement or a number.

| | Count | Share |
|---|---:|---:|
| not linked (shown to the user, never judged) | 41,727 | 41.5% |
| linked, with a time window or hedge (having it is not VIOLATED) | 30,567 | 30.4% |
| linked, plain statement | 17,212 | 17.1% |
| a number threshold | 10,049 | 10.0% |
| linked, one of several cohorts (never VIOLATED) | 969 | 1.0% |

## Spot check: 30 random bullets

Picked by a hash of the trial and the text, so the same bullets come out on every
run. “Reading” is everything the parser stored for the bullet. “Check” was filled
in by the AI assistant that built this project (Claude), reading each row against
its text. It is not a clinician's review.

Result: 29 of 30 checked bullets are read correctly, 2 of them only after a fix that this check led to (27 of 30 before).

| # | Trial | Kind | Text (exact) | Reading | Check |
|---:|---|---|---|---|---|
| 1 | `NCT06598007` | inclusion | Serum creatinine clearance (CrCL) \> 60 mL/min, as per the Cockcroft-Gault Equation: | number: creatinineClearance > 60 mL/min | ok |
| 2 | `NCT06305715` | exclusion | Patient must not have medical contraindications, as determined by treating radiation oncologist, that would preclude safe delivery of radiation therapy. | Radiotherapy (hedge “contraindications”) | partly: the bullet is about contraindications to radiotherapy, not about having had it. The hedge keeps it from being judged. |
| 3 | `NCT05255302` | exclusion | General serious condition such as congestive uncontrolled cardiac failure, uncontrolled cardiac arrythmia, uncontrolled ischemic cardiac disease (unstable angina or history of myocardial infarction within the previous 6 months), history or stroke within the 6 previous months. Patients with a signifi | number: LVEF > 50 % + Heart Failure, Arrhythmias, Cardiac, Heart Diseases, Angina, Unstable, Myocardial Infarction, Stroke (window “within the previous 6 months”; hedge “serious”) | ok |
| 4 | `NCT04679454` | inclusion | Age ≥ 18 years old | not linked | ok (age comes from the trial's structured fields, as a hard filter) |
| 5 | `NCT06733038` | exclusion | Administration of a live, attenuated vaccine within 4 weeks prior to start of study treatment or anticipation that such a live attenuated vaccine will be required during the study; | not linked | ok (no concept for live vaccines, so not linked) |
| 6 | `NCT07321015` | inclusion | Adequate organ function within 14 days (7 days for liver enzymes) before first dose: | not linked | ok |
| 7 | `NCT04389281` | inclusion | The tumor must be measurable as per RECIST criteria. | not linked | ok |
| 8 | `NCT05552755` | inclusion | Left ventricular ejection fraction \>50% as determined on screening echocardiogram (ECHO)/ multi-gated acquisition (MUGA) | number: LVEF > 50 % | ok |
| 9 | `NCT06908070` | inclusion | Patient is willing and able to comply with the protocol for the duration of the study including undergoing treatment and scheduled visits and examinations including follow up. | not linked | ok |
| 10 | `NCT07095023` | exclusion | Myocardial infarction within the past 6 months; | Myocardial Infarction (window “within the past 6 months”) | ok |
| 11 | `NCT07789210` | exclusion | Unrelieved toxic reactions above CTCAE grade 1 caused by any previous anti-tumor treatment (excluding hair loss and ≤ grade 2 neurotoxicity caused by oxaliplatin); | Alopecia, Oxaliplatin (hedge “toxic”) | ok after a fix: oxaliplatin is named only as the cause of a toxicity. This check found that the bullet had no hedge; “toxic” and “excluding” were added to the hedge words. |
| 12 | `NCT06849167` | exclusion | Note: Inactivated seasonal influenza vaccines and COVID-19 vaccines for prevention are allowed within 30 days prior to the first dose, but live attenuated influenza vaccines administered intranasally are not permitted. | Influenza, Human, COVID-19 (window “within 30 days prior to”; hedge “note”) | ok |
| 13 | `NCT06284317` | inclusion | Patients must have no evidence of metastatic disease as assessed by CT scan. | Metastatic disease (denied) | ok |
| 14 | `NCT04421820` | exclusion | (ARM VII): Subjects with microsatellite-high (MSI-H) Tumours | MSI-high / dMMR (hedge “arm”) | ok after a fix: the exclusion applies to one arm only. This check found it was read as general; “arm” and “cohort” were added to the hedge words. |
| 15 | `NCT05563220` | inclusion | Eastern Cooperative Oncology Group performance status of 0 or 1. | number: ECOG <= 1 | ok |
| 16 | `NCT06563986` | inclusion | At least one measurable liver lesion according to the PERCIST 1.0 | not linked | ok |
| 17 | `NCT07217301` | exclusion | Received traditional Chinese medicine with potential antitumor activity or known antitumor indications within 1 week before the first dose of the investigational product. | not linked | ok |
| 18 | `NCT04966663` | exclusion | Intranasal, topical, inhaled corticosteroids or local steroid injections (e.g., intra articular injection). | not linked | ok |
| 19 | `NCT07559760` | inclusion | Expected survival ≥ 3 months. | not linked | ok |
| 20 | `NCT02732171` | inclusion | Anti-coagulation is allowed if target INR \</= 1.5 on a stable dose of warfarin or on a stable dose of anticoagulant for \>2 weeks at time of enrollment. For patients on therapeutic anti-coagulants, medication must be clinically held peri-procedure (bone marrow aspirate) per standard clinical manage | not linked | ok |
| 21 | `NCT06131840` | inclusion | Tumor type: | not linked | ok |
| 22 | `NCT07101601` | exclusion | Patients who have not yet recovered from toxicity related to previous anticancer therapy | Systemic anticancer therapy (denied; hedge “recovered”) | ok |
| 23 | `NCT04147078` | inclusion | Participants with a first diagnosis of gastric cancer, hepatocellular carcinoma, non-small cell lung cancer, colorectal cancer who have undergone a curative resection or ablation | Stomach Neoplasms, Carcinoma, Hepatocellular, Carcinoma, Non-Small-Cell Lung, Colorectal Neoplasms | ok |
| 24 | `NCT05361837` | inclusion | Age 18-65 years, | not linked | ok |
| 25 | `NCT07594067` | inclusion | Absolute neutrophil count ≥ 1000/μL | number: ANC >= 1 10^9/L | ok |
| 26 | `NCT06709859` | exclusion | The presence of malignant pleural effusion | Pleural Effusion, Malignant | ok |
| 27 | `NCT06959550` | exclusion | Acute exacerbation of chronic obstructive pulmonary disease within 4 weeks before enrollment | Pulmonary Disease, Chronic Obstructive (window “within 4 weeks before”) | ok |
| 28 | `NCT06631092` | exclusion | vasectomised partner 2,3 | not linked | ok |
| 29 | `NCT07355205` | exclusion | ALK fusion | ALK positive | ok |
| 30 | `NCT04843865` | exclusion | Had previously received Chinese herbs for their AI-induced musculoskeletal symptoms | not linked | ok |

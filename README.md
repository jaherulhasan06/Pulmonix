# Pulmonix — Explainable AI for Chest X-Ray Analysis

<p align="center">
  <img src="assets/pulmonix.png" alt="Pulmonix Logo" width="140">
</p>

<p align="center">
  <strong>An explainable deep learning-based chest X-ray analysis and decision-support research prototype.</strong>
</p>

## Overview

Pulmonix is an end-to-end artificial intelligence research prototype for multi-label chest X-ray abnormality classification. It combines deep learning, explainable AI, input reliability screening and a desktop application into a unified workflow.

Developed as a B.Tech minor project, Pulmonix uses a fine-tuned DenseNet121 architecture to identify six thoracic findings and generate Grad-CAM visual explanations.

The application supports local CPU inference, patient record management, analysis history, DICOM image processing and structured PDF report generation.

**Pulmonix is intended for academic research and demonstration purposes only. It is not a clinically validated medical device.**

## Key Features

- Multi-label classification of six chest X-ray abnormalities.
- DenseNet121 with transfer learning and weighted fine-tuning.
- Grad-CAM visual explanations for individual findings.
- Mahalanobis distance-based input screening.
- Frontal and lateral view assessment.
- Fixed, class-specific classification thresholds.
- JPG, PNG and DICOM image support.
- Local CPU-based inference without requiring a dedicated GPU.
- Patient registration and record management.
- Searchable analysis history and CSV export.
- Two-page structured PDF reports with QR codes.
- Configurable report letterhead and signature fields.
- Local database storage, backup and restoration.
- Light and dark application themes.
- Windows executable packaging and automated self-tests.

## Supported Findings

| Finding          | Classification Threshold |
| ---------------- | -----------------------: |
| Lung Opacity     |                    0.956 |
| Pleural Effusion |                    0.792 |
| Edema            |                    0.771 |
| Atelectasis      |                    0.964 |
| Cardiomegaly     |                    0.797 |
| Pneumothorax     |                    0.383 |

Thresholds were selected using validation data and locked before held-out evaluation.

The model produces independent scores for each finding, allowing multiple abnormalities to be flagged in the same image.

## System Architecture

```mermaid
flowchart TD
    A[Chest X-Ray Input] --> B[Image Loading and DICOM Decoding]
    B --> C[Image Preprocessing]
    C --> D[DenseNet121 Feature Extraction]
    D --> E[Mahalanobis Input Screening]
    E --> F{Input Status}
    F -->|Reject| G[Analysis Blocked]
    F -->|Pass or Warn| H[Multi-label Classification]
    H --> I[Class-specific Thresholds]
    H --> J[Grad-CAM Explainability]
    I --> K[Analysis Results]
    J --> K
    K --> L[Patient Records and History]
    K --> M[PDF Report Generation]
```

## Model Architecture

| Component              | Specification                        |
| ---------------------- | ------------------------------------ |
| Backbone               | DenseNet121                          |
| Learning approach      | Transfer learning                    |
| Input dimensions       | 224 × 224 × 3                        |
| Feature representation | 1024-dimensional                     |
| Output layer           | Six independent logits               |
| Output activation      | Sigmoid                              |
| Training objective     | Masked binary cross-entropy          |
| Fine-tuning            | Weighted masked binary cross-entropy |
| Explainability         | Grad-CAM                             |
| Deployment             | PyTorch CPU inference                |

Uncertain and missing training annotations are masked rather than automatically treated as negative findings.

## Datasets

The research uses publicly available chest radiograph datasets:

- **CheXpert:** Primary model development and evaluation.
- **NIH ChestX-ray14:** External evaluation and generalization analysis.

Dataset images are not distributed through this repository. Researchers must obtain them from their respective official sources and comply with the applicable data-use agreements.

## Model Performance

### Evaluation Summary

| Evaluation                                       | Macro AUROC |
| ------------------------------------------------ | ----------: |
| CheXpert validation                              |      0.8897 |
| CheXpert held-out test                           |      0.8727 |
| CheXpert official validation subset (234 images) |      0.8634 |
| NIH five-class evaluation (No-Finding negatives) |      0.8744 |

The held-out CheXpert test set contains 22,007 images.

The 95% confidence interval for held-out macro AUROC is 0.8624–0.8849.

The NIH evaluation uses a different negative-label definition and excludes Lung Opacity. Its results are therefore not directly comparable with the CheXpert results.

### Held-out Performance by Finding

| Finding          |  AUROC |
| ---------------- | -----: |
| Lung Opacity     | 0.8655 |
| Pleural Effusion | 0.9571 |
| Edema            | 0.9082 |
| Atelectasis      | 0.7314 |
| Cardiomegaly     | 0.9355 |
| Pneumothorax     | 0.8384 |

Detailed evaluation statistics, confidence intervals and classification thresholds are available in `model/model_a_card.json`.

## Explainable Artificial Intelligence

Pulmonix integrates Gradient-weighted Class Activation Mapping (Grad-CAM) to visualize image regions that contribute to individual model predictions.

The generated heatmaps provide an attribution aid for understanding model behavior. They do not establish precise pathological boundaries or independently confirm clinical findings.

## Input Reliability Screening

The application uses Mahalanobis distance calculated from the model's 1024-dimensional feature representation to identify potentially unsuitable inputs.

| Image Check | Distance        | Application Behavior            |
| ----------- | --------------- | ------------------------------- |
| Pass        | ≤ 465           | Analysis permitted              |
| Warning     | > 465 and ≤ 668 | Analysis permitted with warning |
| Reject      | > 668           | Analysis blocked                |

These bands follow the deployed model card.

Lateral chest radiographs receive a warning because the intended input is a frontal chest radiograph.

Input screening reduces certain unsuitable-input risks but does not guarantee that accepted images are clinically appropriate.

## Desktop Application

### Dashboard

Provides an overview of application activity, recent analyses and navigation to major functions.

### New Analysis

Supports patient information entry, image upload, input screening, multi-label inference and Grad-CAM visualization.

### Patient Management

Supports patient registration, editable records, search, recent analyses and record deletion with confirmation.

### Analysis History

Provides searchable and filterable saved analyses, read-only review, model scores and CSV export.

### Reports

Generates a structured two-page A4 report:

- Page 1: Chest X-ray image and clinician-entered findings, impression and advice.
- Page 2: AI analysis, classification scores, threshold indicators, Grad-CAM and clinical review fields.

The application does not automatically generate clinical diagnoses or declare an examination normal.

### Settings

Includes report customization, theme preferences, model information, storage management, system diagnostics, backup and restoration.

## Application Screenshots

### Dashboard

|                                         |
| --------------------------------------- |
| ![Dashboard](screenshots/dashboard.png) |

### Chest X-Ray Analysis

| New Analysis                                  | Analysis Results                                         |
| --------------------------------------------- | -------------------------------------------------------- |
| ![New Analysis](screenshots/new_analysis.png) | ![Analysis Results](screenshots/new_analysis_result.png) |

### Analysis History

| Analysis History                    |
| ----------------------------------- |
| ![History](screenshots/history.png) |

### Report Page

| Reports                                  |
| ---------------------------------------- |
| ![Settings](screenshots/report_page.png) |

All screenshots are intended for application demonstration.

[View all application screenshots](screenshots/)

## Technology Stack

| Technology   | Purpose                               |
| ------------ | ------------------------------------- |
| Python       | Application development               |
| PyTorch      | Deep learning and inference           |
| Torchvision  | Model architecture                    |
| DenseNet121  | Feature extraction and classification |
| NumPy        | Numerical computation                 |
| PySide6 / Qt | Desktop graphical interface           |
| SQLite       | Local record management               |
| Pillow       | Image processing                      |
| Pydicom      | DICOM decoding                        |
| Segno        | QR code generation                    |
| PyInstaller  | Windows executable packaging          |

## Project Structure

```text
Pulmonix/
├── .github/
├── assets/
│   ├── pulmonix.ico
│   └── pulmonix.png
├── model/
│   ├── model_a_weights.pt
│   ├── model_a_config.json
│   ├── model_a_card.json
│   └── gate_view_params.npz
├── pulmonix/
│   ├── core/
│   │   ├── engine.py
│   │   ├── db.py
│   │   ├── dicom.py
│   │   ├── report.py
│   │   ├── backup.py
│   │   ├── diagnostics.py
│   │   └── settings.py
│   ├── ui/
│   │   ├── pages/
│   │   ├── main_window.py
│   │   ├── workers.py
│   │   └── theme.py
│   ├── paths.py
│   └── selftest.py
├── tests/
├── tools/
├── main.py
├── requirements.txt
├── requirements-build.txt
├── build_windows.bat
├── Pulmonix.spec
├── BUILD.md
├── .gitignore
└── README.md
```

## Installation

### Prerequisites

- Windows 10 or Windows 11, 64-bit.
- Python 3.12 recommended.
- Git.
- Internet connection for dependency installation.

A dedicated GPU is not required for application inference.

### Clone the Repository

```bash
git clone https://github.com/jaherulhasan06/Pulmonix.git
cd Pulmonix
```

### Create a Virtual Environment

```powershell
python -m venv venv
.\venv\Scripts\Activate.ps1
```

### Install Dependencies

```bash
python -m pip install --upgrade pip
pip install torch torchvision --index-url https://download.pytorch.org/whl/cpu
pip install -r requirements.txt
```

### Model Files

Ensure that the following files are available in the `model/` directory:

```text
model_a_weights.pt
model_a_config.json
model_a_card.json
gate_view_params.npz
```

### Launch the Application

```bash
python main.py
```

## Testing

Run the application self-test:

```bash
python main.py --selftest
```

Verify model loading and input screening using suitable, de-identified test images:

```powershell
python tools\smoke_test.py path\to\chest_xray.jpg path\to\ordinary_photo.jpg
```

Application regression tests:

```powershell
python tests\test_phase2.py
python tests\test_phase3.py
python tests\test_phase4.py
python tests\test_phase5.py
python tests\test_phase6.py
python tests\test_phase7.py
```

Generate demonstration screenshots using synthetic data:

```bash
python tools/demo_screenshots.py screenshots
```

## Building the Windows Executable

Run the provided Windows build script:

```powershell
.\build_windows.bat --zip
```

The packaged application is generated under:

```text
dist/Pulmonix/Pulmonix.exe
```

The build uses a one-folder distribution. Distribute the entire packaged folder rather than the executable alone.

See [BUILD.md](BUILD.md) for detailed build instructions, verification procedures and troubleshooting.

## Data Privacy

Application records are stored locally in:

```text
%LOCALAPPDATA%\Pulmonix
```

The storage location can be overridden using the `PULMONIX_DATA` environment variable.

Patient records, medical images, reports and backups may contain sensitive information. They must not be committed to a public Git repository.

DICOM headers may contain personally identifiable information. Only de-identified or synthetic data should be used for public demonstrations.

## Limitations

- Pulmonix is an academic research prototype, not an approved medical device.
- Model outputs are scores, not calibrated probabilities of disease.
- Predictions may contain false positives and false negatives.
- Atelectasis demonstrates comparatively lower classification reliability.
- Frontal chest radiographs are the intended input.
- Performance may vary across institutions, imaging devices and patient populations.
- Grad-CAM is an attribution method rather than a validated lesion segmentation technique.
- Input screening does not guarantee diagnostic reliability.
- All clinical interpretation requires qualified professional review.

## Future Work

- Improve cross-dataset generalization.
- Improve classification performance for lower-reliability findings.
- Investigate uncertainty estimation and confidence calibration.
- Expand the supported abnormality categories.
- Conduct independent clinical validation.
- Improve deployment portability and accessibility.

## Acknowledgements

This project was developed as part of a B.Tech minor project.

Acknowledgements are extended to the project team, academic supervisors, dataset providers and the open-source communities supporting PyTorch, Torchvision, Qt and medical imaging research.

## Medical Disclaimer

Pulmonix is provided for educational and research purposes only. It must not be used as a substitute for professional medical advice, diagnosis or treatment.

---

**Pulmonix — Explainable AI for Chest X-Ray Analysis**

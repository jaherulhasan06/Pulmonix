"""Shared constants. Thresholds here are only a fallback for screens shown before the model has loaded;
the engine always reads the authoritative values from model/model_a_config.json."""
FINDINGS = ["Lung Opacity", "Pleural Effusion", "Edema", "Atelectasis", "Cardiomegaly", "Pneumothorax"]

DEFAULT_THRESHOLDS = {
    "Lung Opacity": 0.956, "Pleural Effusion": 0.792, "Edema": 0.771,
    "Atelectasis": 0.964, "Cardiomegaly": 0.797, "Pneumothorax": 0.383,
}

SEX_OPTIONS = ["Not specified", "Male", "Female", "Other"]
PAGE_SIZE = 10

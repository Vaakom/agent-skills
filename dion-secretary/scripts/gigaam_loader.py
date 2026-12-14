"""Load the official GigaAM-v4 RNNT model from local, preinstalled assets."""
from pathlib import Path


def load(download_root, offline=False):
    import gigaam

    root = Path(download_root)
    required = [root / "v4_rnnt.ckpt", root / "v4_rnnt_raw_tokenizer.model",
                root / "v4_rnnt_e2e_tokenizer.model"]
    if offline:
        missing = [str(path) for path in required if not path.is_file()]
        if missing:
            raise RuntimeError("GigaAM-v4 assets missing; offline load will not download: " + ", ".join(missing))
    model = gigaam.load_model("v4_rnnt", fp16_encoder=False, use_flash=False,
                              device="cpu", download_root=str(root))
    return model.eval()

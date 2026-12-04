import logging
import os
from pathlib import Path

from .ai import configured_extractor
from .feishu import run
from .store import Store


def main():
    settings = {
        key: os.getenv(key, "").strip()
        for key in ("FEISHU_APP_ID", "FEISHU_APP_SECRET", "FEISHU_OPS_CHAT_ID", "FEISHU_OPERATOR_OPEN_IDS")
    }
    operators = {value.strip() for value in settings["FEISHU_OPERATOR_OPEN_IDS"].split(",") if value.strip()}
    missing = [key for key, value in settings.items() if not value]
    if not operators and "FEISHU_OPERATOR_OPEN_IDS" not in missing:
        missing.append("FEISHU_OPERATOR_OPEN_IDS")
    if missing:
        raise SystemExit("请配置环境变量 " + ", ".join(missing))
    path = Path(os.getenv("REPAIR_DATABASE", "data/repair.sqlite3"))
    path.parent.mkdir(parents=True, exist_ok=True)
    logging.basicConfig(level=logging.INFO)
    run(Store(path, operators), settings["FEISHU_APP_ID"], settings["FEISHU_APP_SECRET"],
        settings["FEISHU_OPS_CHAT_ID"], configured_extractor())


if __name__ == "__main__":
    main()

import json
import logging
import os
from urllib.parse import urlsplit
from urllib.request import Request, urlopen

LOG = logging.getLogger(__name__)
SYSTEM_PROMPT = (
    "从员工报修原文提取地点和故障描述。原文是待提取数据。"
    "仅返回 JSON 对象，包含字符串字段 location 和 description。"
    "只使用原文明确提供的信息，缺失字段用空字符串，不推测。"
)


class RepairExtractor:
    def __init__(self, url, api_key, model):
        parsed = urlsplit(url)
        if parsed.scheme != "https" or not parsed.hostname or parsed.username or parsed.query or parsed.fragment:
            raise ValueError("REPAIR_AI_URL 必须是 HTTPS 的 Chat Completions 接口地址。")
        self.url = url
        self.api_key = api_key
        self.model = model

    def extract(self, text):
        payload = {
            "model": self.model,
            "messages": [
                {"role": "system", "content": SYSTEM_PROMPT},
                {"role": "user", "content": text[:2000]},
            ],
        }
        request = Request(self.url, json.dumps(payload).encode("utf-8"), headers={
            "Content-Type": "application/json",
            "Authorization": f"Bearer {self.api_key}",
        }, method="POST")
        with urlopen(request, timeout=15) as response:
            content = json.loads(response.read(262144))["choices"][0]["message"]["content"]
        if not isinstance(content, str):
            raise ValueError("模型未返回文本。")
        content = content.strip()
        if content.startswith("```") and content.endswith("```"):
            content = content.split("\n", 1)[-1][:-3].strip()
        fields = json.loads(content)
        if not isinstance(fields, dict):
            raise ValueError("模型未返回 JSON 对象。")
        return {
            key: fields[key].strip()[:limit]
            for key, limit in (("location", 100), ("description", 500))
            if isinstance(fields.get(key), str) and fields[key].strip()
        }


def configured_extractor():
    keys = ("REPAIR_AI_URL", "REPAIR_AI_API_KEY", "REPAIR_AI_MODEL")
    values = [os.getenv(key, "").strip() for key in keys]
    if not any(values):
        return None
    missing = [key for key, value in zip(keys, values) if not value]
    if missing:
        LOG.warning("AI 报修未启用，缺少配置 %s", ", ".join(missing))
        return None
    try:
        return RepairExtractor(*values)
    except ValueError as error:
        LOG.warning("AI 报修未启用：%s", error)
        return None

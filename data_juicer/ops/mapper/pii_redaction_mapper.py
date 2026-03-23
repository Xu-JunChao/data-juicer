from typing import Dict, Optional

from loguru import logger

from data_juicer.ops.base_op import OPERATORS, Mapper
from data_juicer.utils.constant import Fields
from data_juicer.utils.lazy_loader import LazyLoader
from data_juicer.utils.model_utils import prepare_model, get_model

openai = LazyLoader("openai")

OP_NAME = "pii_redaction_mapper"


@OPERATORS.register_module(OP_NAME)
class PIIRedactionMapper(Mapper):
    """使用 LLM 检测并脱敏敏感信息 (PII Redaction)。

    该算子调用 LLM API (如 Ollama) 识别文本中的敏感信息，并用占位符替换。
    支持的敏感信息类型包括：
    - 个人隐私：姓名、身份证号、手机号、邮箱、地址等
    - 商业机密：公司名、商业秘密等
    - 财务信息：银行卡号、金额等
    - 认证信息：密码、token、密钥等

    敏感信息会被替换为对应的占位符，如 [NAME]、[ID_NUMBER]、[PHONE] 等。
    """

    DEFAULT_SYSTEM_PROMPT = """你是一个专业的数据脱敏助手。你的任务是识别文本中的敏感信息 (PII)，并将其替换为对应的占位符标签。

## 敏感信息类型及占位符

| 类型 | 占位符 | 示例 |
|------|--------|------|
| 人名 | [NAME] | 张三 → [NAME] |
| 身份证号 | [ID_NUMBER] | 110101199001011234 → [ID_NUMBER] |
| 手机号 | [PHONE] | 13800138000 → [PHONE] |
| 固定电话 | [LANDLINE] | 010-12345678 → [LANDLINE] |
| 邮箱地址 | [EMAIL] | test@example.com → [EMAIL] |
| 详细地址 | [ADDRESS] | 北京市朝阳区 xx 路 xx 号 → [ADDRESS] |
| 公司/组织名 | [ORGANIZATION] | XX 有限公司 → [ORGANIZATION] |
| 银行卡号 | [BANK_CARD] | 6222021234567890123 → [BANK_CARD] |
| 密码/密钥 | [SECRET] | password123 → [SECRET] |
| URL 链接 | [URL] | https://example.com → [URL] |
| IP 地址 | [IP] | 192.168.1.1 → [IP] |
| 日期时间 | [DATE] | 2024 年 1 月 1 日 → [DATE] |
| 金额 | [MONEY] | 10000 元 → [MONEY] |

## 输出要求

1. 保持原文本的结构和语义不变
2. 仅替换敏感信息部分，其他内容保持原样
3. 使用上述占位符格式，不要添加额外说明
4. 直接返回脱敏后的文本，不要包含 JSON 或其他格式

## 示例

输入：
张三的身份证号是 110101199001011234，手机号 13800138000，住在北京市朝阳区。

输出：
[NAME] 的身份证号是 [ID_NUMBER]，手机号 [PHONE]，住在 [ADDRESS]。
"""

    def __init__(
        self,
        api_model: str = "qwen2.5:7b",
        api_endpoint: Optional[str] = None,
        base_url: str = "http://localhost:11434/v1",
        system_prompt: Optional[str] = None,
        try_num: int = 3,
        model_params: Optional[Dict] = None,
        sampling_params: Optional[Dict] = None,
        **kwargs,
    ):
        """初始化 PII 脱敏算子。

        :param api_model: LLM 模型名称 (如 qwen2.5:7b)
        :param api_endpoint: API 端点路径，默认为 /chat/completions
        :param base_url: API 基础 URL，默认为 Ollama 本地地址
        :param system_prompt: 自定义 system prompt
        :param try_num: 重试次数
        :param model_params: 模型初始化参数
        :param sampling_params: 采样参数 (如 temperature, top_p 等)
        :param kwargs: 其他参数
        """
        super().__init__(**kwargs)

        self.system_prompt = system_prompt or self.DEFAULT_SYSTEM_PROMPT
        self.try_num = try_num
        self.sampling_params = sampling_params or {}

        # 添加默认采样参数
        if "temperature" not in self.sampling_params:
            self.sampling_params["temperature"] = 0.1
        if "top_p" not in self.sampling_params:
            self.sampling_params["top_p"] = 0.95
        if "max_tokens" not in self.sampling_params:
            self.sampling_params["max_tokens"] = 4096

        # 使用 prepare_model 创建模型工厂函数（可序列化）
        # Ollama 需要 api_key 占位符
        model_kwargs = {
            "endpoint": api_endpoint or "/chat/completions",
            "base_url": base_url,
            "api_key": "ollama",  # Ollama 不需要真实 key
        }

        self.model_key = prepare_model(
            model_type="api", model=api_model, **model_kwargs
        )

    def call_llm(self, text: str, rank=None) -> str:
        """调用 LLM 进行敏感信息识别和脱敏。"""
        # 在 worker 进程中获取模型实例（避免序列化问题）
        model = get_model(model_key=self.model_key, rank=rank)

        messages = [
            {"role": "system", "content": self.system_prompt},
            {"role": "user", "content": f"请对以下文本进行脱敏处理：\n\n{text}"},
        ]

        for attempt in range(self.try_num):
            try:
                result = model(messages, **self.sampling_params)
                if result and len(result.strip()) > 0:
                    return result.strip()
            except Exception as e:
                logger.warning(f"LLM 调用失败 (尝试 {attempt + 1}/{self.try_num}): {e}")

        # 如果所有尝试都失败，返回原文本
        logger.warning(f"LLM 调用失败 {self.try_num} 次，返回原文本")
        return text

    def process_single(self, sample, rank=None):
        """处理单个样本的脱敏。"""
        text = sample.get(self.text_key, "")

        if not text or not isinstance(text, str):
            return sample

        # 调用 LLM 进行脱敏（传入 rank 以便获取模型）
        redacted_text = self.call_llm(text, rank=rank)

        # 更新文本
        sample[self.text_key] = redacted_text

        # 记录脱敏信息
        if Fields.meta not in sample:
            sample[Fields.meta] = {}
        sample[Fields.meta]["pii_redacted"] = True

        return sample

    def process_batched(self, samples, rank=None):
        """批量处理样本的脱敏。"""
        texts = samples[self.text_key]

        for i, text in enumerate(texts):
            if not text or not isinstance(text, str):
                continue

            redacted_text = self.call_llm(text, rank=rank)
            samples[self.text_key][i] = redacted_text

            if Fields.meta not in samples:
                samples[Fields.meta] = [{} for _ in range(len(texts))]
            samples[Fields.meta][i]["pii_redacted"] = True

        return samples

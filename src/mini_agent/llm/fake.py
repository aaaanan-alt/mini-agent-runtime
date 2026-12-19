from collections import deque
from collections.abc import Iterable

from mini_agent.llm.base import ModelRequest, ModelResponse


class FakeLLMClient:
    def __init__(self, script: Iterable[ModelResponse | Exception]):
        self._script = deque(script)
        self.requests: list[ModelRequest] = []

    async def chat(self, request: ModelRequest) -> ModelResponse:
        self.requests.append(request.model_copy(deep=True))

        if not self._script:
            raise AssertionError(f"第 {len(self.requests)} 次模型调用超出了预设脚本")

        step = self._script.popleft()

        if isinstance(step, Exception):
            raise step

        return step.model_copy(deep=True)

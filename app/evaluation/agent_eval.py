"""复跑真实开发库多轮任务，单列注入的失败与空证据场景，不将其统计成模型准确率。"""

import json
import unittest
from time import perf_counter

from app.config import ROOT


# 按场景编号把 unittest 的耗时和错误对回任务清单。跳过的测试也会使验收失败，避免将未执行场景计入通过数。
def main():
    suite = unittest.defaultTestLoader.discover(str(ROOT/"tests/integration"), pattern="test_workflows.py")
    tasks = json.loads((ROOT/"tests/fixtures/tasks.json").read_text(encoding="utf-8"))
    elapsed = {}

    class Timed(unittest.TextTestResult):
        def startTest(self, test):
            self.start_at = perf_counter()
            super().startTest(test)

        def stopTest(self, test):
            elapsed[test.id()] = round((perf_counter() - self.start_at)*1000, 1)
            super().stopTest(test)

    result = unittest.TextTestRunner(resultclass=Timed).run(suite)
    failures = {test.id(): trace.splitlines()[-1] for test, trace in result.failures + result.errors}
    for task in tasks:
        name = f"test_workflows.Workflows.test_flow_{task['scenario']:02}"
        task.update(ms=elapsed.get(name), error=failures.get(name))
    if len(elapsed) != len(tasks) or result.skipped or any(t["ms"] is None for t in tasks):
        raise SystemExit("任务未全部执行，请检查开发库")
    out = ROOT / "reports/workflows.json"
    out.parent.mkdir(exist_ok=True)
    out.write_text(json.dumps({"tasks": tasks, "passed":len(tasks)-len(failures)},
                              ensure_ascii=False, indent=2), encoding="utf-8")
    if not result.wasSuccessful():
        raise SystemExit(1)


if __name__ == "__main__":
    main()

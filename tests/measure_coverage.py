"""Запуск из корня проекта: python tests/measure_coverage.py. Нужны coverage.py и GCC с gcov."""

import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory


ROOT = Path(__file__).resolve().parents[1]
BUILD = ROOT / "build"
NATIVE = BUILD / "coverage-native"


def toolchain():
    """Берём gcov из того же комплекта, что и gcc, включая MinGW из Qt."""
    gcc = shutil.which("gcc")
    if not gcc and os.name == "nt":
        gcc = next(Path("C:/Qt/Tools").glob("mingw*_64/bin/gcc.exe"), None)
    if not gcc:
        raise SystemExit("Для замера покрытия C добавьте GCC и gcov в PATH.")
    gcov = Path(gcc).with_name("gcov.exe" if os.name == "nt" else "gcov")
    if not gcov.is_file():
        raise SystemExit(f"Не найден gcov из комплекта GCC — {gcov}")
    return gcc, gcov


def compile_native(gcc, env):
    """Тестовая библиотека хранится отдельно от поставляемой с программой."""
    dest = NATIVE / "assets/native"
    dest.mkdir(parents=True, exist_ok=True)
    lib = dest / ("depth_win64.dll" if os.name == "nt" else "libdepth.so")
    (NATIVE / "depth_buffer.gcda").unlink(missing_ok=True)
    subprocess.run([gcc, "-O0", "-fPIC", "--coverage", "-c", "../../rendering/depth_buffer.c",
                    "-o", "depth_buffer.o"], cwd=NATIVE, env=env, check=True)
    subprocess.run([gcc, "-fPIC", "-c", "../../tests/native_alloc.c", "-o", "native_alloc.o"],
                   cwd=NATIVE, env=env, check=True)
    subprocess.run([gcc, "-shared", "--coverage", "depth_buffer.o", "native_alloc.o",
                    "-Wl,--wrap=calloc", "-o", lib.relative_to(NATIVE), "-lm"],
                   cwd=NATIVE, env=env, check=True)
    env["SWXML_NATIVE_TEST_ROOT"] = str(NATIVE)
    # Относительный путь работает и с русскими именами родительских каталогов в MinGW.
    env["GCOV_PREFIX_STRIP"] = "99"
    env["GCOV_PREFIX"] = str(NATIVE.relative_to(ROOT))


def report_native(gcov, env):
    subprocess.run([gcov, "-b", "-c", "depth_buffer.gcno"], cwd=NATIVE, env=env, check=True)
    if not (NATIVE / "depth_buffer.gcda").is_file():
        raise SystemExit("Нет данных gcov. Проверьте, что тесты C были запущены.")
    report = NATIVE / "depth_buffer.c.gcov"
    lines = branches = hit = taken = 0
    for row in report.read_text(encoding="utf-8").splitlines():
        if row.startswith("branch "):
            branches += 1
            if " taken " in row and int(row.split(" taken ")[1].split()[0]) > 0:
                taken += 1
        elif ":" in row:
            counter = row.split(":", 1)[0].strip().rstrip("*")
            if counter.isdigit() or counter in ("#####", "====="):
                lines += 1
                hit += counter.isdigit() and int(counter) > 0
    print(f"C · строки {hit}/{lines} ({hit/lines:.2%}) · ветви {taken}/{branches} ({taken/branches:.2%})")
    print(report)


def main():
    if not sys.platform.startswith(("linux", "win32")):
        raise SystemExit("Сборка для измерения покрытия C поддерживает Windows и Linux.")
    gcc, gcov = toolchain()
    env = dict(os.environ, SWXML_MEASURE="1", PYTHONUTF8="1")
    env["PATH"] = str(Path(gcc).parent) + os.pathsep + env.get("PATH", "")
    local = BUILD / "coverage-tools"
    if (local / "coverage").is_dir():
        env["PYTHONPATH"] = os.pathsep.join(filter(None, (str(local), env.get("PYTHONPATH"))))
    cmd = [sys.executable, "-m", "coverage"]
    subprocess.run([*cmd, "--version"], cwd=ROOT, env=env, check=True)
    compile_native(gcc, env)
    # Оба процесса записывают отдельные данные. Предыдущие прогоны не влияют на отчёт.
    with TemporaryDirectory(dir=BUILD) as temp:
        config = Path(temp) / "coverage.ini"
        config.write_text("[run]\nbranch = True\nsource = mainwindow,core,ui,rendering\n", encoding="utf-8")
        env.update(COVERAGE_RCFILE=str(config), COVERAGE_FILE=str(Path(temp) / ".coverage"))
        run = subprocess.run([*cmd, "run", "--parallel-mode", "tests/run_tests.py", *sys.argv[1:]],
                             cwd=ROOT, env=env)
        subprocess.run([*cmd, "combine"], cwd=ROOT, env=env, check=True)
        data = BUILD / "coverage-app.json"
        subprocess.run([*cmd, "json", "-o", data], cwd=ROOT, env=env, check=True)
        subprocess.run([*cmd, "html", "-d", BUILD / "coverage-html", "--precision=2",
                        "--title", "Покрытие тестами SW XML Editor"], cwd=ROOT, env=env, check=True)
    report = json.loads(data.read_text(encoding="utf-8"))
    vulkan = next(v["summary"] for k, v in report["files"].items() if Path(k).name == "vulkan_view.py")
    for name, info in (("Python", report["totals"]), ("vulkan_view.py", vulkan)):
        print(f"{name} · строки {info['covered_lines']/info['num_statements']:.2%} · "
              f"ветви {info['covered_branches']/info['num_branches']:.2%} · всего {info['percent_covered']:.2f}%")
    report_native(gcov, env)
    return run.returncode


if __name__ == "__main__":
    sys.exit(main())

# femx-studio agent guidance

Follow any applicable parent-workspace guidance in addition to this file.

## Python style

- Use Ruff only as a linter. Run `ruff check studio tests` after changing
  Python code.
- Do not run Black, YAPF, or `ruff format`; function signatures use the
  repository's manually maintained visual-alignment style.
- Keep a function signature on one line when it fits within 88 columns.
- When a signature must span lines, keep the first parameter on the `def` line,
  align subsequent parameters under the first parameter, and place the closing
  parenthesis after the final parameter:

  ```python
  def function_name(first: FirstType,
                    second: SecondType,
                    third: ThirdType) -> ReturnType:
  ```

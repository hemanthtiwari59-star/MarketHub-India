import { Linter } from 'eslint'
import js from '@eslint/js'
import ts from 'typescript'
import { readFileSync, readdirSync } from 'node:fs'

// ESLint inspects JS control flow. tsc separately checks types and unused bindings.
const lint = new Linter()
for (const file of readdirSync('frontend', { recursive: true }).filter((f) =>
  /\.[jt]sx?$/.test(f),
)) {
  const { outputText } = ts.transpileModule(readFileSync('frontend/' + file, 'utf8'), {
    fileName: file,
    compilerOptions: {
      allowJs: true,
      target: ts.ScriptTarget.ES2022,
      module: ts.ModuleKind.ESNext,
      jsx: ts.JsxEmit.ReactJSX,
    },
  })
  const issues = lint.verify(outputText, {
    rules: {
      ...js.configs.recommended.rules,
      'no-undef': 'off',
      'no-unused-vars': 'off',
      'no-debugger': 'error',
      'no-alert': 'error',
    },
  })
  for (const issue of issues) {
    console.error(file, issue.message, issue.ruleId)
    process.exitCode = 1
  }
}

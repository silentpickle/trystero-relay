import js from "@eslint/js";
import tseslint from "typescript-eslint";

const MAX_COMPLEXITY = 15;
const MAX_DEPTH = 2;

export default tseslint.config(
  { ignores: [".venv", "stats/vendor"] },
  js.configs.recommended,
  ...tseslint.configs.strictTypeChecked,
  ...tseslint.configs.stylisticTypeChecked,
  {
    languageOptions: {
      parserOptions: { projectService: true, tsconfigRootDir: import.meta.dirname },
    },
    rules: {
      complexity: ["error", MAX_COMPLEXITY],
      "max-depth": ["error", MAX_DEPTH],
      "@typescript-eslint/no-magic-numbers": ["error", { ignore: [0, 1, -1], enforceConst: true }],
      // node:test returns a promise from test() that the runner itself waits for.
      "@typescript-eslint/no-floating-promises": [
        "error",
        { allowForKnownSafeCalls: [{ from: "package", name: "test", package: "node:test" }] },
      ],
    },
  },
  {
    // Browser code; tsc already reports names that don't exist.
    files: ["stats/*.js"],
    rules: { "no-undef": "off" },
  },
  {
    // Config files are plain JS outside the typed project.
    files: ["eslint.config.js"],
    ...tseslint.configs.disableTypeChecked,
  },
);

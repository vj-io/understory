import js from "@eslint/js";
import hooks from "eslint-plugin-react-hooks";
import tseslint from "typescript-eslint";

export default tseslint.config(
  { ignores: ["dist", "dist-snapshot", "node_modules", "test-results", "playwright-report", ".cache"] },
  js.configs.recommended,
  tseslint.configs.strict,
  hooks.configs.flat["recommended-latest"],
  {
    rules: {
      "no-restricted-syntax": ["error", {
        selector: "JSXAttribute[name.name='dangerouslySetInnerHTML']",
        message: "Names and texts come from uploads: render them as text.",
      }],
    },
  },
  { files: ["mock/**", "fixtures/**"], rules: { "@typescript-eslint/no-unused-vars": ["error", { ignoreRestSiblings: true }] }, languageOptions: { globals: { document: "readonly", process: "readonly", console: "readonly", Buffer: "readonly", URL: "readonly", setTimeout: "readonly", setInterval: "readonly", clearInterval: "readonly" } } },
);

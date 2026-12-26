{
  lib,
  python3Packages,
}:

python3Packages.buildPythonApplication {
  pname = "conquest-lsp";
  # The same line that hatchling reads
  version = (lib.importTOML ./pyproject.toml).project.version;
  pyproject = true;

  src = lib.fileset.toSource {
    root = ./.;
    fileset = lib.fileset.unions [
      ./pyproject.toml
      ./README.md
      ./data
      ./server
      ./tests
    ];
  };

  build-system = [ python3Packages.hatchling ];

  nativeCheckInputs = [ python3Packages.unittestCheckHook ];
  unittestFlags = [
    "-s"
    "tests"
  ];
  pythonImportsCheck = [ "conquest_lsp" ];

  meta = {
    description = "Language server for CONQUEST input files";
    mainProgram = "conquest-lsp";
  };
}

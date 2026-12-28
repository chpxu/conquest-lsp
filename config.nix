{ pkgs, ... }: {
  languages = {
    python = {
      enable = true;
      version = "314";
      uv.enable = true;
      uv.ruff = true;
    };
    js.enable = true;
    js.packageManager = pkgs.npm;
  };
}

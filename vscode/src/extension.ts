import { homedir } from "node:os";
import {
  commands,
  type ExtensionContext,
  languages,
  type TextDocument,
  window,
  workspace,
} from "vscode";
import { LanguageClient } from "vscode-languageclient/node";
import { isCoordinateFile } from "./coordinates";

const INPUT = "conquest";
const COORDS = "conquest_coords";
const ION = "conquest_ion";

let client: LanguageClient | undefined;

async function startServer(): Promise<void> {
  const settings = workspace.getConfiguration("conquest");
  const command = settings
    .get("server.path", "conquest-lsp")
    .replace(/^~(?=[\\/])/, homedir());

  client = new LanguageClient(
    "conquest",
    "CONQUEST",
    { command },
    {
      documentSelector: [INPUT, COORDS, ION].flatMap((language) => [
        { language, scheme: "file" },
        { language, scheme: "untitled" },
      ]),
      initializationOptions: { extraTags: settings.get("extraTags", []) },
    },
  );
  try {
    await client.start();
  } catch {
    const open = "Open Settings";
    const choice = await window.showErrorMessage(
      `Could not start '${command}'. Install conquest-lsp, or set its full path in the settings.`,
      open,
    );
    if (choice === open) {
      await commands.executeCommand(
        "workbench.action.openSettings",
        "conquest.server.path",
      );
    }
  }
}

async function stopServer(): Promise<void> {
  if (client?.needsStop()) {
    await client.stop();
  }
  client = undefined;
}

async function restartServer(): Promise<void> {
  await stopServer();
  await startServer();
}

/** Files already recognised, so that a language chosen by hand is not undone. */
const recognised = new Set<string>();

/** Coordinate files can have any name, so look for one in IO.Coordinates. */
async function detectCoordinates(document: TextDocument): Promise<void> {
  const { uri, languageId } = document;
  if (
    uri.scheme !== "file" ||
    languageId === INPUT ||
    languageId === COORDS ||
    languageId === ION ||
    recognised.has(uri.fsPath) ||
    !(await isCoordinateFile(uri.fsPath)) ||
    document.isClosed
  ) {
    return;
  }
  recognised.add(uri.fsPath);
  await languages.setTextDocumentLanguage(document, COORDS);
}

async function detectAll(): Promise<void> {
  await Promise.all(workspace.textDocuments.map(detectCoordinates));
}

export async function activate(context: ExtensionContext): Promise<void> {
  context.subscriptions.push(
    commands.registerCommand("conquest.restartServer", restartServer),
    workspace.onDidOpenTextDocument(detectCoordinates),
    workspace.onDidSaveTextDocument(async (document) => {
      if (document.languageId === INPUT) {
        await detectAll(); // IO.Coordinates may have changed
      }
    }),
    workspace.onDidChangeConfiguration(async (event) => {
      if (event.affectsConfiguration("conquest")) {
        await restartServer();
      }
    }),
  );
  await detectAll();
  void startServer(); // not awaited: its error message waits for the user
}

export function deactivate(): Promise<void> {
  return stopServer();
}

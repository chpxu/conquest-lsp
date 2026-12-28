import { readdir, readFile, realpath } from "node:fs/promises";
import * as path from "node:path";

const INPUT_NAME = "Conquest_input";
const COORDINATES = /^[ \t]*io\.coordinates[ \t=:]+["'`]?([^\s"'`#!;]+)/im;

/** The file with symbolic links resolved, or undefined if it does not exist. */
async function resolved(file: string): Promise<string | undefined> {
  return realpath(file).catch(() => undefined);
}

/** Does a Conquest_input in this folder, or the one above, name this file? */
export async function isCoordinateFile(file: string): Promise<boolean> {
  if (path.basename(file).startsWith(INPUT_NAME)) {
    return false;
  }
  const target = await resolved(file);
  if (!target) {
    return false;
  }
  const folder = path.dirname(file);
  for (const dir of new Set([folder, path.dirname(folder)])) {
    const names = await readdir(dir).catch(() => []);
    for (const name of names.filter((n) => n.startsWith(INPUT_NAME))) {
      const text = await readFile(path.join(dir, name), "utf8").catch(() => "");
      const coordinates = COORDINATES.exec(text)?.[1]; // CONQUEST uses the first
      if (
        coordinates &&
        (await resolved(path.resolve(dir, coordinates))) === target
      ) {
        return true;
      }
    }
  }
  return false;
}

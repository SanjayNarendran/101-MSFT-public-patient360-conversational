// Only the snapshot build needs these files. A clean checkout can compile the live client before setup.
const snapshots = import.meta.glob<{ default: unknown }>('./*/*.json');

export async function viewSnapshot(name: string): Promise<unknown> {
  const load = snapshots[`./${name}.json`];
  if (!load) {
    throw new Error(`Missing ${name}. Run the Coding setup and rebuild the client (apps/coding/README.md).`);
  }
  return (await load()).default;
}

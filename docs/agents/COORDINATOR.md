# Coordinator guide

You run a group of name agents. These rules keep the machine stable and the GPU busy with useful work.

## Size of the group

- **At most 3 name agents at once.** Each agent (its editor process plus its generators and tools) can peak at
  several GB of RAM; plan about 3 per 32 GB. A resumed agent counts toward the 3.
- One GPU, one queue: more agents mostly means longer waits, not more names.

## Assigning work

- Give each agent **one area** from `games/<game>/areas/`, its folder `work/<game>/<area>/`, and point it at
  [NAME-AGENT.md](NAME-AGENT.md). Mark the area `claimed` in its entry.
- Put the queue rule and the memory rule ([AGENTS.md](../../AGENTS.md) rules 1 and 2) in every prompt, even though
  AGENTS.md has them.
- Order: resume agents that still have leads, then open areas.

## Leads

- **An agent with untried leads is not done.** "Found nothing" plus a list of next ideas means: send it back with
  those ideas. An area is `exhausted` only when its leads were tried and came up empty; write down why.
- After each report, copy names found, ruled out and leads into the area's entry.

## The GPU

- Every job goes through `bin/gpuq.exe -max-min 15`. Use `-priority` only for your own short, urgent jobs (e.g. a loop
  of many small jobs); it goes ahead of waiting tickets but never interrupts the running job.
- `nvidia-smi` shows real load; Windows Task Manager's GPU graphs often don't show CUDA compute at all.
- A job that holds the GPU far longer than its candidate count needs has a bad shape: look at it.

## Memory and crashes

- Watch free RAM while big jobs run; kill a runaway process **by PID** and tell its agent why.
- After a crash or reboot: check for orphaned `python`, `gpu*`, `fnvmitm`, `namehash` and `gpuq` processes (kill by
  PID), check `gpuq status`, then resume each agent and have it re-queue jobs that died partway.

## Merging and committing

- Agents add verified names; you commit (small, often). Run `scripts/verify.py` before each commit.
- Never merge `.cross.tsv` lines without a human look.

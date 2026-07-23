from asammdf import MDF
import numpy as np

mdf = MDF("00000001.MF4")

# Actual populated CAN group
GROUP = 21

can_id = mdf.get(
    "CAN_DataFrame.ID",
    group=GROUP,
    index=3
)

bus = mdf.get(
    "CAN_DataFrame.BusChannel",
    group=GROUP,
    index=2
)

dlc = mdf.get(
    "CAN_DataFrame.DLC",
    group=GROUP,
    index=5
)

print("=" * 80)
print("CAN BUS ANALYSIS")
print("=" * 80)

print("Total CAN frames:", len(can_id.samples))
print("Bus:", np.unique(bus.samples))
print()

# Count every CAN ID
ids, counts = np.unique(
    can_id.samples.astype(np.uint32),
    return_counts=True
)

# Sort by frequency
order = np.argsort(counts)[::-1]

print("Unique CAN IDs:", len(ids))
print()

print("-" * 50)
print("CAN ID       Decimal       Frames")
print("-" * 50)

for i in order:
    print(
        f"0x{ids[i]:03X}       "
        f"{ids[i]:5d}       "
        f"{counts[i]:8d}"
    )

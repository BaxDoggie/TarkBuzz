Real crops of the health figure, recorded in game at 3440x1440 with
tools/record_samples.py. Each is exactly `HEALTH_FIGURE_REGION` (129x294).

The recorder of the time stopped 17 px short of the feet, so the bottom 17
rows of every crop are black padding.

| File | Seconds into the recording | What is on screen |
| --- | --- | --- |
| health_healthy_dark.png | 10.0 | Full health over a dark scene |
| health_light_damage_bright.png | 150.4 | Light damage (head hue 38, rest 46-53) over a bright sky |
| health_light_damage_faded.png | 120.1 | The same light damage, figure faded over black |
| health_damaged_black_arm_bright.png | 170.2 | Screen-right arm destroyed, rest yellow, bright background |
| health_damaged_red_head.png | 190.0 | Head red, screen-right arm destroyed, rest yellow |
| health_hidden_inventory.png | 92.1 | Inventory open, figure not shown |
| health_hidden_death.png | 210.0 | Death screen, figure not shown |
| health_pink_wall.png | 174.5 | Damaged figure over a strongly coloured wall |

Second recording (live raid, `20261201-131516_live_test`), with the
recorder's 20 px margin cut off:

| File | Seconds | What is on screen |
| --- | --- | --- |
| health_healthy_bright.png | 153.2 | Full health over a washed-out white sky |
| health_damaged_olive.png | 616.3 | Olive limbs (hue 37-38), thorax red, screen-right arm destroyed |
| health_sky_not_inventory.png, inventory_sky_not_inventory.png | 462.3 | In raid; the tab bar check alone matched (dark train car under bright sky) |
| health_open.png, inventory_open.png | 436.0 | Inventory open |

The inventory_*.png crops are the tab bar area, saved from screen (455, 5).

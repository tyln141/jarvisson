import unittest

from actions.hardware_inventory import format_hardware_inventory


class HardwareInventoryTests(unittest.TestCase):
    def test_formats_inventory_without_serial_numbers(self):
        result = format_hardware_inventory(
            {
                "cpu": [
                    {
                        "name": "Example CPU",
                        "physical_cores": 6,
                        "logical_processors": 12,
                        "current_mhz": 3200,
                    }
                ],
                "motherboard": [{"manufacturer": "Example", "product": "Board 1"}],
                "bios": [{"version": "1.2.3"}],
                "gpu": [{"name": "Example GPU", "adapter_ram_bytes": 8 * 1024 ** 3}],
                "memory": [
                    {
                        "capacity_bytes": 16 * 1024 ** 3,
                        "speed_mhz": 3200,
                        "manufacturer": "Example RAM",
                        "locator": "DIMM 1",
                    }
                ],
                "disks": [{"model": "Example SSD", "size_bytes": 512 * 1024 ** 3}],
                "operating_system": [{"caption": "Windows", "version": "10.0", "build": "1"}],
            }
        )

        self.assertIn("Example CPU", result)
        self.assertIn("Example GPU", result)
        self.assertIn("16.0 GB", result)
        self.assertNotIn("SerialNumber", result)


if __name__ == "__main__":
    unittest.main()

#!/usr/bin/env python3
import psutil

# Monitor memory usage
print(f"Memory: {psutil.virtual_memory().percent}%")

"""Inventory check only; frozen result schemas are validated separately."""
def exact_job_inventory(keys,expected):
    if len(keys)!=len(set(keys)) or set(keys)!=expected:
        raise ValueError('Missing, duplicate or unexpected analyzer result')
    return set(keys)

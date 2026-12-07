# Copyright (C) 2026 Sartography
# SPDX-License-Identifier: LGPL-3.0-or-later

"""Python versions of the two decision tables for the policy-owner rehearsal."""


def queue(amount, missingPO, lowConfidence, threshold=10_000):
    if missingPO and amount > threshold:
        return 'AP approval'
    if lowConfidence:
        return 'Data quality'
    return 'Default'


def invoice(amount, bankChanged, threshold=500):
    if bankChanged:
        return 'review'
    if amount < threshold:
        return 'approve'
    return 'review'

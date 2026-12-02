// The words a case is made of. These mirror backend/src/app/exceptions/constants.py.

export const TYPE_LABELS = {
  delay: 'Delay',
  failed_attempt: 'Failed attempt',
  wrong_address: 'Wrong address',
  damaged: 'Damaged',
  refused: 'Refused',
  missed_pickup: 'Missed pickup',
  other: 'Other',
}

export const CASE_STATUS_LABELS = {
  open: 'Open',
  in_progress: 'In progress',
  waiting: 'Waiting',
  resolved: 'Resolved',
}

export const WAITING_ON_LABELS = { customer: 'customer', carrier: 'carrier' }

export const SEGMENT_LABELS = {
  key_account: 'Key account',
  business: 'Business',
  occasional: 'Occasional',
}

export const OUTCOME_LABELS = {
  redelivered: 'Redelivered',
  delivered_late: 'Delivered late',
  address_corrected: 'Address corrected',
  reshipped: 'Reshipped',
  returned_to_sender: 'Returned to sender',
  credited: 'Credited',
  no_action_needed: 'No action needed',
}

// What a driver picks on Not delivered (constants.DRIVER_REASONS), in the order shown.
export const DRIVER_REASONS = [
  { code: 'nobody_home', label: 'Nobody home' },
  { code: 'wrong_address', label: 'Wrong address' },
  { code: 'damaged', label: 'Damaged' },
  { code: 'refused', label: 'Refused' },
  { code: 'other', label: 'Other' },
]

export function driverReasonLabel(code) {
  return DRIVER_REASONS.find((r) => r.code === code)?.label ?? null
}

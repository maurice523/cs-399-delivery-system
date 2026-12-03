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

// The work actions a person logs from the case page (constants.WORK_ACTIONS), as the form offers them.
export const ACTION_LABELS = {
  called_customer: 'Called the customer',
  contacted_carrier: 'Contacted the carrier',
  contacted_driver: 'Contacted the driver',
  scheduled_redelivery: 'Scheduled a redelivery',
  requested_reship: 'Requested a reship',
  confirmed_address: 'Confirmed the address',
  issued_credit: 'Issued a credit',
  note: 'Note only',
}

// What a customer-service ticket is about (schemas.TicketCategory); each is the case type it opens.
export const TICKET_CATEGORIES = ['delay', 'failed_attempt', 'wrong_address', 'damaged', 'other']

// Where a timeline entry came from (TimelineEntryOut.source), in words.
export const TIMELINE_SOURCE_LABELS = {
  event: 'Shipment event',
  ticket: 'Customer ticket',
  action: 'Case history',
  message: 'Customer update',
}

// Which system reported a shipment event (TimelineEntryOut.origin).
export const ORIGIN_LABELS = {
  driver_app: 'Driver app',
  store: 'Store website',
  carrier_portal: 'Carrier portal',
  cs_ticket: 'Customer service',
  system: 'Automatic',
}

export const STAFF_ROLE_LABELS = {
  manager: 'Manager',
  dispatcher: 'Dispatcher',
  customer_service: 'Customer service',
}

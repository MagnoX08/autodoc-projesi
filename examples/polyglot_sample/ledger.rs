/// `LedgerEntry` (struct) tanımı.
pub struct LedgerEntry {
    pub id: u64,
    pub amount: f64,
}

/// `apply_fee` işlevi (apply fee).
/// * `amount` - `f64` tipinde amount değeri.
/// * `fee_rate` - `f64` tipinde fee rate değeri.
pub fn apply_fee(amount: f64, fee_rate: f64) -> f64 {
    amount + (amount * fee_rate)
}

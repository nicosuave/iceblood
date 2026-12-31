import IcebloodVerify.Compiled.RealKey.Contract

namespace IcebloodVerify.Compiled.RealKey

open IcebloodVerify.Blood
open IcebloodVerify.Compiled.RealKey.Generated
open IcebloodVerify.Compiled.RealKey.Spec

private theorem maxValue_toBitVec :
    Int64.maxValue.toBitVec = (0x7fffffffffffffff#64 : BitVec 64) := by
  decide

private theorem infBits_toInt :
    ((0x7ff0000000000000 : Int64)).toInt = (0x7ff0000000000000 : Int) := by
  decide

private theorem nanKey_toInt :
    NAN_KEY.toInt = (0x7fffffffffffffff : Int) := by
  decide

private theorem size_toBitVec (bits : Int64) :
    (bits &&& Int64.maxValue).toBitVec = bits.toBitVec &&& (0x7fffffffffffffff#64 : BitVec 64) := by
  rw [Int64.toBitVec_and, maxValue_toBitVec]

private theorem size_msb_false (bits : Int64) :
    (bits &&& Int64.maxValue).toBitVec.msb = false := by
  rw [size_toBitVec, BitVec.msb_and]
  have h : (0x7fffffffffffffff#64 : BitVec 64).msb = false := by decide
  simp [h]

theorem size_toInt (bits : Int64) :
    (bits &&& Int64.maxValue).toInt = Int.ofNat (ieeeMag bits) := by
  rw [Int64.toInt, BitVec.toInt_eq_msb_cond, size_msb_false]
  simp [ieeeMag]

theorem size_gt_inf_iff_isNaN (bits : Int64) :
    (bits &&& Int64.maxValue) > (0x7ff0000000000000 : Int64) ↔ isNaN bits := by
  change (0x7ff0000000000000 : Int64) < (bits &&& Int64.maxValue) ↔ isNaN bits
  rw [int64_lt_iff_toInt, infBits_toInt, size_toInt]
  unfold isNaN
  simp only [Int.ofNat_eq_natCast]
  omega

theorem bits_neg_iff_ieeeSign (bits : Int64) :
    bits < (0 : Int64) ↔ ieeeSign bits = true := by
  rw [int64_lt_iff_toInt]
  change bits.toInt < 0 ↔ bits.toBitVec.msb = true
  exact int64_toInt_neg_iff_msb bits

theorem neg_size_toInt {bits : Int64} (h : ¬isNaN bits) :
    (-(bits &&& Int64.maxValue)).toInt = -(Int.ofNat (ieeeMag bits)) := by
  have hmag : ieeeMag bits ≤ 0x7ff0000000000000 := by
    unfold isNaN at h
    omega
  rw [Int64.toInt_neg, size_toInt]
  change Int.bmod (-(Int.ofNat (ieeeMag bits))) (2 ^ 64) = -(Int.ofNat (ieeeMag bits))
  rw [Int.bmod_eq_of_le_mul_two] <;> (simp only [Int.ofNat_eq_natCast]; omega)

theorem real_key_toInt_of_not_isNaN {bits : Int64} (h : ¬isNaN bits) :
    (real_key bits).toInt = ieeeOrderRank bits := by
  unfold real_key ieeeOrderRank
  have hnotgt : ¬((bits &&& Int64.maxValue) > (0x7ff0000000000000 : Int64)) :=
    mt (size_gt_inf_iff_isNaN bits).mp h
  rw [if_neg hnotgt]
  by_cases hneg : bits < (0 : Int64)
  · have hsign : ieeeSign bits = true := (bits_neg_iff_ieeeSign bits).mp hneg
    rw [if_pos hneg, if_pos hsign]
    exact neg_size_toInt h
  · have hsign : ieeeSign bits = false := by
      cases hs : ieeeSign bits with
      | false => rfl
      | true => exact absurd ((bits_neg_iff_ieeeSign bits).mpr hs) hneg
    rw [if_neg hneg, if_neg (by simp [hsign])]
    exact size_toInt bits

theorem ieeeOrderRank_lt_nan {bits : Int64} (h : ¬isNaN bits) :
    ieeeOrderRank bits < NAN_KEY.toInt := by
  unfold isNaN at h
  unfold ieeeOrderRank
  rw [nanKey_toInt]
  cases ieeeSign bits <;> simp <;> omega

theorem real_key_zeros :
    real_key (0 : Int64) = 0 ∧ real_key Int64.minValue = 0 := by
  decide

theorem real_key_eq_nan_iff (bits : Int64) :
    isNaN bits ↔ real_key bits = NAN_KEY := by
  constructor
  · intro hnan
    unfold real_key
    rw [if_pos ((size_gt_inf_iff_isNaN bits).mpr hnan)]
  · intro heq
    by_cases hnan : isNaN bits
    · exact hnan
    · exfalso
      have h1 : (real_key bits).toInt = NAN_KEY.toInt := congrArg Int64.toInt heq
      rw [real_key_toInt_of_not_isNaN hnan] at h1
      have hlt := ieeeOrderRank_lt_nan hnan
      omega

theorem real_key_lt_nan_of_not_isNaN (bits : Int64) (h : ¬isNaN bits) :
    real_key bits < NAN_KEY := by
  rw [int64_lt_iff_toInt, real_key_toInt_of_not_isNaN h]
  exact ieeeOrderRank_lt_nan h

theorem real_key_lt_iff (a b : Int64) (ha : ¬isNaN a) (hb : ¬isNaN b) :
    ieeeLt a b ↔ real_key a < real_key b := by
  unfold ieeeLt
  rw [int64_lt_iff_toInt, real_key_toInt_of_not_isNaN ha, real_key_toInt_of_not_isNaN hb]
  simp [ha, hb]

theorem real_key_eq_iff (a b : Int64) (ha : ¬isNaN a) (hb : ¬isNaN b) :
    ieeeEq a b ↔ real_key a = real_key b := by
  unfold ieeeEq
  rw [int64_eq_iff_toInt, real_key_toInt_of_not_isNaN ha, real_key_toInt_of_not_isNaN hb]
  simp [ha, hb]

private theorem int64_toInt_of_toNat_lt {x : Int64} (h : x.toBitVec.toNat < 2 ^ 63) :
    x.toInt = Int.ofNat x.toBitVec.toNat := by
  rw [Int64.toInt, BitVec.toInt_eq_toNat_cond]
  have h2 : 2 * x.toBitVec.toNat < 2 ^ 64 := by omega
  rw [if_pos h2]
  rfl

private theorem int64_toInt_of_toNat_ge {x : Int64} (h : 2 ^ 63 ≤ x.toBitVec.toNat) :
    x.toInt = Int.ofNat x.toBitVec.toNat - 2 ^ 64 := by
  rw [Int64.toInt, BitVec.toInt_eq_toNat_cond]
  have h2 : ¬(2 * x.toBitVec.toNat < 2 ^ 64) := by omega
  rw [if_neg h2]
  rfl

private theorem int64_lt_zero_iff_toNat (x : Int64) :
    x < (0 : Int64) ↔ 2 ^ 63 ≤ x.toBitVec.toNat := by
  rw [int64_lt_iff_toInt]
  have hlt := x.toBitVec.isLt
  have h0 : (0 : Int64).toInt = 0 := by decide
  rw [h0]
  by_cases h : x.toBitVec.toNat < 2 ^ 63
  · rw [int64_toInt_of_toNat_lt h]
    simp only [Int.ofNat_eq_natCast]
    omega
  · have hge : 2 ^ 63 ≤ x.toBitVec.toNat := by omega
    rw [int64_toInt_of_toNat_ge hge]
    simp only [Int.ofNat_eq_natCast]
    omega

private theorem step_toNat (v : Int64) (byte : UInt8) :
    (((v <<< (8 : Int64)) ||| Int64.ofInt (Int.ofNat byte.toNat)).toBitVec).toNat =
      (v.toBitVec.toNat * 256 + byte.toNat) % 2 ^ 64 := by
  have hb : byte.toNat < 256 := byte.toBitVec.isLt
  have hshl_nat : (v <<< (8 : Int64)).toBitVec.toNat = (v.toBitVec.toNat % 2 ^ 56) <<< 8 := by
    rw [Int64.toBitVec_shiftLeft]
    have h8 : (Int64.toBitVec 8).smod 64 = (8#64 : BitVec 64) := by decide
    rw [h8]
    have hbv : (v.toBitVec <<< (8#64 : BitVec 64)).toNat = (v.toBitVec <<< (8 : Nat)).toNat := rfl
    rw [hbv, BitVec.toNat_shiftLeft, Nat.shiftLeft_eq, Nat.shiftLeft_eq]
    omega
  have hbyte_nat : (Int64.ofInt (Int.ofNat byte.toNat)).toBitVec.toNat = byte.toNat := by
    rw [Int64.toBitVec_ofInt]
    simp only [BitVec.toNat_ofInt, Int.ofNat_eq_natCast]
    have hcast : ((byte.toNat : Int) % (2 ^ 64 : Nat)).toNat = byte.toNat := by omega
    exact hcast
  rw [Int64.toBitVec_or, BitVec.toNat_or, hshl_nat, hbyte_nat]
  rw [← Nat.shiftLeft_add_eq_or_of_lt (i := 8) (by omega) (v.toBitVec.toNat % 2 ^ 56)]
  rw [Nat.shiftLeft_eq]
  omega

private theorem unsignedBE_lt (xs : List UInt8) :
    unsignedBE xs < 256 ^ xs.length := by
  induction xs with
  | nil => simp [unsignedBE]
  | cons x rest ih =>
    simp only [unsignedBE, List.length_cons, Nat.pow_succ]
    have hx : x.toNat < 256 := x.toBitVec.isLt
    have hmul : x.toNat * 256 ^ rest.length ≤ 255 * 256 ^ rest.length :=
      Nat.mul_le_mul_right _ (by omega)
    omega

private theorem unsignedBE_append (pre suf : List UInt8) :
    unsignedBE (pre ++ suf) = unsignedBE pre * 256 ^ suf.length + unsignedBE suf := by
  induction pre with
  | nil => simp [unsignedBE]
  | cons x rest ih =>
    simp only [List.cons_append, unsignedBE, List.length_append, ih, Nat.pow_add]
    rw [Nat.add_mul, Nat.mul_assoc, Nat.add_assoc]

private theorem unsignedBE_eq_zero_iff (xs : List UInt8) :
    unsignedBE xs = 0 ↔ xs.all (fun b => b == (0 : UInt8)) = true := by
  induction xs with
  | nil => simp [unsignedBE]
  | cons x rest ih =>
    simp only [unsignedBE, List.all_cons, Bool.and_eq_true, beq_iff_eq]
    have hpow : 0 < 256 ^ rest.length := Nat.pow_pos (by omega)
    constructor
    · intro h
      have hx0 : x.toNat = 0 := by
        by_cases h0 : x.toNat = 0
        · exact h0
        · have h1 : 1 * 256 ^ rest.length ≤ x.toNat * 256 ^ rest.length :=
            Nat.mul_le_mul_right _ (by omega)
          omega
      have hrest0 : unsignedBE rest = 0 := by
        rw [hx0, Nat.zero_mul, Nat.zero_add] at h
        exact h
      exact ⟨UInt8.toNat_inj.mp hx0, ih.mp hrest0⟩
    · rintro ⟨rfl, hrest⟩
      rw [ih.mpr hrest]
      simp

private theorem unsignedBE_eq_max_iff (xs : List UInt8) :
    unsignedBE xs = 256 ^ xs.length - 1 ↔ xs.all (fun b => b == (255 : UInt8)) = true := by
  induction xs with
  | nil => simp [unsignedBE]
  | cons x rest ih =>
    simp only [unsignedBE, List.length_cons, List.all_cons, Bool.and_eq_true, beq_iff_eq,
      Nat.pow_succ]
    have hx : x.toNat < 256 := x.toBitVec.isLt
    have hrest_lt : unsignedBE rest < 256 ^ rest.length := unsignedBE_lt rest
    have hpow : 1 ≤ 256 ^ rest.length := Nat.one_le_pow _ _ (by omega)
    constructor
    · intro h
      have hx255 : x.toNat = 255 := by
        by_cases h255 : x.toNat = 255
        · exact h255
        · have hle : x.toNat ≤ 254 := by omega
          have hmul : x.toNat * 256 ^ rest.length ≤ 254 * 256 ^ rest.length :=
            Nat.mul_le_mul_right _ hle
          omega
      have hrest_max : unsignedBE rest = 256 ^ rest.length - 1 := by
        rw [hx255] at h
        omega
      have hx_eq : x = (255 : UInt8) := UInt8.toNat_inj.mp hx255
      exact ⟨hx_eq, ih.mp hrest_max⟩
    · rintro ⟨rfl, hrest⟩
      rw [ih.mpr hrest]
      have h255 : (255 : UInt8).toNat = 255 := by decide
      rw [h255]
      omega

private def int_be_loop : List UInt8 → Nat → Nat → Int64 → Option Int64
  | [], _, _, v => some v
  | byte :: rest, len, i, v =>
    if i + 8 < len then
      if byte != (if v < 0 then (255 : UInt8) else (0 : UInt8)) then
        none
      else
        let v := if i + 8 ≥ len then (v <<< (8 : Int64)) ||| Int64.ofInt (Int.ofNat byte.toNat) else v
        int_be_loop rest len (i + 1) v
    else
      let v := if i + 8 ≥ len then (v <<< (8 : Int64)) ||| Int64.ofInt (Int.ofNat byte.toNat) else v
      int_be_loop rest len (i + 1) v

private def int_be_ref : List UInt8 → Option Int64
  | [] => none
  | b0 :: bs =>
    let b := b0 :: bs
    let v0 : Int64 := if b0 ≥ (128 : UInt8) then (-1 : Int64) else 0
    match int_be_loop b b.length 0 v0 with
    | none => none
    | some v =>
      if decide (b.length > 8) && (decide (v < 0) != decide (b0 ≥ (128 : UInt8))) then
        none
      else
        some v

private def int_be_step (b : List UInt8) (v : Int64) (i : UInt64) : LoopFlow Int64 (Option Int64) :=
  if ((i + 8) < (listLenU64 (b))) then
    if ((listGetU64 (b) (i)) != (
      if (v < 0) then
        (255 : UInt8)
      else
        (0 : UInt8)
    )) then
      LoopFlow.done (none)
    else
        let v :=
          if ((i + 8) ≥ (listLenU64 (b))) then
            let v := ((v <<< 8) ||| (BloodToI64.toI64 ((listGetU64 (b) (i)))))
            v
          else
            v
      LoopFlow.next (v)
  else
      let v :=
        if ((i + 8) ≥ (listLenU64 (b))) then
          let v := ((v <<< 8) ||| (BloodToI64.toI64 ((listGetU64 (b) (i)))))
          v
        else
          v
    LoopFlow.next (v)

private theorem uint64_ofNat_toNat (n : Nat) :
    (UInt64.ofNat n).toNat = n % 2 ^ 64 := by
  change (BitVec.ofNat 64 n).toNat = n % 2 ^ 64
  exact BitVec.toNat_ofNat n 64

private theorem uint64_ofNat_toNat_of_lt {n : Nat} (hn : n < UInt64.size) :
    (UInt64.ofNat n).toNat = n := by
  rw [uint64_ofNat_toNat]
  exact Nat.mod_eq_of_lt hn

private theorem listLenU64_toNat {α : Type} (xs : List α) (h : xs.length < UInt64.size) :
    (listLenU64 xs).toNat = xs.length :=
  uint64_ofNat_toNat_of_lt h

private theorem uint64_ofNat_add_eight_toNat {k : Nat} (hk : k + 8 < UInt64.size) :
    (UInt64.ofNat k + (8 : UInt64)).toNat = k + 8 := by
  rw [UInt64.toNat_add, uint64_ofNat_toNat_of_lt (by omega)]
  have h8 : (8 : UInt64).toNat = 8 := by decide
  rw [h8]
  exact Nat.mod_eq_of_lt hk

private theorem listGetU64_ofNat {b : List UInt8} {k : Nat} (hk : k < b.length)
    (hsize : b.length < UInt64.size) :
    listGetU64 b (UInt64.ofNat k) = b[k] := by
  unfold listGetU64
  rw [uint64_ofNat_toNat_of_lt (by omega)]
  simp [List.getD_eq_getElem?_getD, hk]

private theorem rangeU64_self (a : UInt64) : rangeU64 a a = [] := by
  simp [rangeU64]

private theorem rangeU64_step {k len : Nat} (hk : k < len) (hlen : len < UInt64.size) :
    rangeU64 (UInt64.ofNat k) (UInt64.ofNat len) =
      UInt64.ofNat k :: rangeU64 (UInt64.ofNat (k + 1)) (UInt64.ofNat len) := by
  unfold rangeU64
  rw [uint64_ofNat_toNat_of_lt hlen,
      uint64_ofNat_toNat_of_lt (by omega),
      uint64_ofNat_toNat_of_lt (by omega)]
  have hdiff : len - k = (len - (k + 1)) + 1 := by omega
  rw [hdiff, List.range_succ_eq_map, List.map_cons, List.map_map]
  congr 1
  · apply UInt64.toNat_inj.mp
    simp
  · apply List.map_congr_left
    intro d _
    simp only [Function.comp_apply]
    apply UInt64.toNat_inj.mp
    simp only [UInt64.toNat_add, uint64_ofNat_toNat]
    rw [← Nat.add_mod, ← Nat.add_mod]
    congr 1
    omega

private theorem foldLoop_eq_int_be_loop (b : List UInt8) (hbound : b.length + 8 < UInt64.size)
    (n : Nat) :
    ∀ (k : Nat) (_hk : k + n = b.length) (v : Int64),
      foldLoop (rangeU64 (UInt64.ofNat k) (listLenU64 b)) v (int_be_step b) =
        match int_be_loop (b.drop k) b.length k v with
        | none => LoopFlow.done none
        | some w => LoopFlow.next w := by
  induction n with
  | zero =>
    intro k hk v
    have hkeq : k = b.length := by omega
    subst hkeq
    unfold listLenU64
    rw [rangeU64_self, List.drop_length]
    rfl
  | succ n ih =>
    intro k hk v
    have hklt : k < b.length := by omega
    have hlen_lt : b.length < UInt64.size := by omega
    have hdrop : b.drop k = b[k] :: b.drop (k + 1) := List.drop_eq_getElem_cons hklt
    have hrange : rangeU64 (UInt64.ofNat k) (listLenU64 b) =
        UInt64.ofNat k :: rangeU64 (UInt64.ofNat (k + 1)) (listLenU64 b) :=
      rangeU64_step hklt hlen_lt
    rw [hrange, hdrop]
    unfold foldLoop
    have hlt_iff : (UInt64.ofNat k + (8 : UInt64) < listLenU64 b) ↔ (k + 8 < b.length) := by
      rw [UInt64.lt_iff_toNat_lt, uint64_ofNat_add_eight_toNat (by omega),
          listLenU64_toNat b hlen_lt]
    have hge_iff : (UInt64.ofNat k + (8 : UInt64) ≥ listLenU64 b) ↔ (k + 8 ≥ b.length) := by
      change (listLenU64 b ≤ UInt64.ofNat k + (8 : UInt64)) ↔ (b.length ≤ k + 8)
      rw [UInt64.le_iff_toNat_le, uint64_ofNat_add_eight_toNat (by omega),
          listLenU64_toNat b hlen_lt]
    have hget : listGetU64 b (UInt64.ofNat k) = b[k] := listGetU64_ofNat hklt hlen_lt
    unfold int_be_step int_be_loop
    rw [hget]
    by_cases hlt : k + 8 < b.length
    · have hlt' : UInt64.ofNat k + (8 : UInt64) < listLenU64 b := hlt_iff.mpr hlt
      have hnotge : ¬(k + 8 ≥ b.length) := by omega
      have hnotge' : ¬(UInt64.ofNat k + (8 : UInt64) ≥ listLenU64 b) := mt hge_iff.mp hnotge
      simp only [hlt, hlt', hnotge, hnotge', ↓reduceIte]
      by_cases hne : (b[k] != if v < 0 then (255 : UInt8) else (0 : UInt8)) = true
      · simp [hne]
      · rw [if_neg hne, if_neg hne]
        exact ih (k + 1) (by omega) v
    · have hnotlt' : ¬(UInt64.ofNat k + (8 : UInt64) < listLenU64 b) := mt hlt_iff.mp hlt
      have hge : k + 8 ≥ b.length := by omega
      have hge' : UInt64.ofNat k + (8 : UInt64) ≥ listLenU64 b := hge_iff.mpr hge
      simp only [hlt, hnotlt', hge, hge', ↓reduceIte]
      exact ih (k + 1) (by omega) ((v <<< (8 : Int64)) ||| Int64.ofInt (Int.ofNat b[k].toNat))

private theorem int_be_eq_ref (b : List UInt8) (hbound : b.length + 8 < UInt64.size) :
    int_be b = int_be_ref b := by
  cases b with
  | nil => rfl
  | cons b0 bs =>
    have hlen_lt : (b0 :: bs).length < UInt64.size := by omega
    have hlen_toNat : (listLenU64 (b0 :: bs)).toNat = (b0 :: bs).length :=
      listLenU64_toNat (b0 :: bs) hlen_lt
    have hlen_ne0 : (listLenU64 (b0 :: bs) == (0 : UInt64)) = false := by
      rw [beq_eq_false_iff_ne]
      intro h
      have h0 : (listLenU64 (b0 :: bs)).toNat = 0 := by rw [h]; decide
      rw [hlen_toNat] at h0
      simp at h0
    have hget0 : listGetU64 (b0 :: bs) 0 = b0 := rfl
    have hgt8_iff : (listLenU64 (b0 :: bs) > (8 : UInt64)) ↔ ((b0 :: bs).length > 8) := by
      change ((8 : UInt64) < listLenU64 (b0 :: bs)) ↔ (8 < (b0 :: bs).length)
      rw [UInt64.lt_iff_toNat_lt, hlen_toNat]
      have h8 : (8 : UInt64).toNat = 8 := by decide
      rw [h8]
    unfold int_be int_be_ref
    simp only [hlen_ne0, Bool.false_eq_true, ↓reduceIte, hget0]
    let v0 : Int64 := if b0 ≥ (128 : UInt8) then (-1 : Int64) else 0
    have hfold : foldLoop (rangeU64 (0 : UInt64) (listLenU64 (b0 :: bs))) v0 (int_be_step (b0 :: bs)) =
        match int_be_loop (b0 :: bs) (b0 :: bs).length 0 v0 with
        | none => LoopFlow.done none
        | some w => LoopFlow.next w := by
      have h := foldLoop_eq_int_be_loop (b0 :: bs) hbound (b0 :: bs).length 0 (by omega) v0
      simpa using h
    change (match foldLoop (rangeU64 0 (listLenU64 (b0 :: bs))) v0 (int_be_step (b0 :: bs)) with
      | .done _ret => _ret
      | .next v =>
        if listLenU64 (b0 :: bs) > 8 then
          if (decide (v < 0) != decide (b0 ≥ 128)) then none else some v
        else some v) = _
    rw [hfold]
    cases int_be_loop (b0 :: bs) (b0 :: bs).length 0 v0 with
    | none => rfl
    | some w =>
      simp only [hgt8_iff]
      by_cases hgt : (b0 :: bs).length > 8
      · simp only [hgt, decide_true, Bool.true_and, ↓reduceIte]
      · simp only [hgt, decide_false, Bool.false_and, Bool.false_eq_true, ↓reduceIte]

private theorem int_be_loop_tail (bs : List UInt8) (len i : Nat) (v : Int64) (hi : i + 8 ≥ len) :
    ∃ w : Int64, int_be_loop bs len i v = some w ∧
      w.toBitVec.toNat = (v.toBitVec.toNat * 256 ^ bs.length + unsignedBE bs) % 2 ^ 64 := by
  induction bs generalizing i v with
  | nil =>
    refine ⟨v, rfl, ?_⟩
    simp only [List.length_nil, Nat.pow_zero, Nat.mul_one, unsignedBE, Nat.add_zero]
    exact (Nat.mod_eq_of_lt v.toBitVec.isLt).symm
  | cons byte rest ih =>
    unfold int_be_loop
    have hnotlt : ¬(i + 8 < len) := by omega
    simp only [hnotlt, ↓reduceIte, hi]
    let v' : Int64 := (v <<< (8 : Int64)) ||| Int64.ofInt (Int.ofNat byte.toNat)
    obtain ⟨w, hw_eq, hw_nat⟩ := ih (i + 1) v' (by omega)
    refine ⟨w, hw_eq, ?_⟩
    rw [hw_nat, step_toNat]
    simp only [List.length_cons, unsignedBE, Nat.pow_succ]
    have hmod :
        ((v.toBitVec.toNat * 256 + byte.toNat) % 2 ^ 64 * 256 ^ rest.length + unsignedBE rest) % 2 ^ 64 =
        ((v.toBitVec.toNat * 256 + byte.toNat) * 256 ^ rest.length + unsignedBE rest) % 2 ^ 64 := by
      rw [Nat.add_mod, Nat.mul_mod, Nat.mod_mod, ← Nat.mul_mod, ← Nat.add_mod]
    rw [hmod]
    have halg :
        (v.toBitVec.toNat * 256 + byte.toNat) * 256 ^ rest.length + unsignedBE rest =
        v.toBitVec.toNat * (256 ^ rest.length * 256) + (byte.toNat * 256 ^ rest.length + unsignedBE rest) := by
      rw [Nat.add_mul, Nat.mul_assoc, Nat.mul_comm 256 (256 ^ rest.length), Nat.add_assoc]
    rw [halg]

private theorem int_be_loop_prefix (pre suf : List UInt8) (len i : Nat) (v : Int64)
    (hlen : i + pre.length + 8 = len) :
    int_be_loop (pre ++ suf) len i v =
      if pre.all (fun byte => byte == (if v < 0 then (255 : UInt8) else (0 : UInt8)))
      then int_be_loop suf len (i + pre.length) v
      else none := by
  induction pre generalizing i with
  | nil =>
    simp
  | cons byte rest ih =>
    simp only [List.cons_append, List.length_cons, List.all_cons] at hlen ⊢
    conv => lhs; unfold int_be_loop
    have hlt : i + 8 < len := by omega
    have hnotge : ¬(i + 8 ≥ len) := by omega
    simp only [hlt, hnotge, ↓reduceIte]
    cases hbeq : (byte == if v < 0 then (255 : UInt8) else (0 : UInt8))
    · simp [bne, hbeq]
    · simp only [bne, hbeq, Bool.not_true, Bool.false_eq_true, ↓reduceIte, Bool.true_and]
      rw [ih (i + 1) (by omega)]
      have hi : i + 1 + rest.length = i + (rest.length + 1) := by omega
      rw [hi]

private theorem pow256_le_pow2_64 {n : Nat} (hn : n ≤ 8) : 256 ^ n ≤ 2 ^ 64 := by
  calc
    256 ^ n ≤ 256 ^ 8 := Nat.pow_le_pow_right (by omega) hn
    _ = 2 ^ 64 := by decide

private theorem pow256_le_pow2_56 {n : Nat} (hn : n ≤ 7) : 256 ^ n ≤ 2 ^ 56 := by
  calc
    256 ^ n ≤ 256 ^ 7 := Nat.pow_le_pow_right (by omega) hn
    _ = 2 ^ 56 := by decide

private theorem int_be_short {b : List UInt8} (hne : b ≠ []) (hlen : b.length ≤ 8) :
    ∃ v : Int64, int_be_ref b = some v ∧ fitsI64 (signedBE b) = true ∧ v.toInt = signedBE b := by
  cases b with
  | nil => exact absurd rfl hne
  | cons b0 bs =>
    have hbs_len : bs.length ≤ 7 := by simp at hlen; omega
    have hlen_not_gt : ¬((b0 :: bs).length > 8) := by omega
    unfold int_be_ref
    by_cases hsign : b0 ≥ (128 : UInt8)
    · have hsignNat : b0.toNat ≥ 128 := UInt8.le_iff_toNat_le.mp hsign
      simp only [hsign, ↓reduceIte]
      obtain ⟨w, hw_eq, hw_nat⟩ := int_be_loop_tail (b0 :: bs) (b0 :: bs).length 0 (-1 : Int64) (by omega)
      rw [hw_eq]
      simp only [hlen_not_gt, decide_false, Bool.false_and, Bool.false_eq_true, ↓reduceIte]
      have hm1_nat : (-1 : Int64).toBitVec.toNat = 2 ^ 64 - 1 := by decide
      rw [hm1_nat] at hw_nat
      have hpow_le : 256 ^ (b0 :: bs).length ≤ 2 ^ 64 := pow256_le_pow2_64 hlen
      have hpow_pos : 1 ≤ 256 ^ (b0 :: bs).length := Nat.one_le_pow _ _ (by omega)
      have hbs_pow_le : 256 ^ bs.length ≤ 2 ^ 56 := pow256_le_pow2_56 hbs_len
      have hu_lt : unsignedBE (b0 :: bs) < 256 ^ (b0 :: bs).length := unsignedBE_lt (b0 :: bs)
      have hu_lo : 128 * 256 ^ bs.length ≤ unsignedBE (b0 :: bs) := by
        simp only [unsignedBE]
        have := Nat.mul_le_mul_right (256 ^ bs.length) hsignNat
        omega
      have hpow_eq : 256 ^ (b0 :: bs).length = 256 * 256 ^ bs.length := by
        simp [Nat.pow_succ, Nat.mul_comm]
      let m : Nat := 2 ^ 64 - 256 ^ (b0 :: bs).length + unsignedBE (b0 :: bs)
      have hm_lo : 2 ^ 63 ≤ m := by
        dsimp [m]
        omega
      have hm_hi : m < 2 ^ 64 := by
        dsimp [m]
        omega
      have halg : (2 ^ 64 - 1) * 256 ^ (b0 :: bs).length + unsignedBE (b0 :: bs) =
          (256 ^ (b0 :: bs).length - 1) * 2 ^ 64 + m := by
        dsimp [m]
        have h1 : (2 ^ 64 - 1) * 256 ^ (b0 :: bs).length + 256 ^ (b0 :: bs).length =
            2 ^ 64 * 256 ^ (b0 :: bs).length := by
          rw [Nat.sub_mul, Nat.one_mul]
          have hle : 256 ^ (b0 :: bs).length ≤ 2 ^ 64 * 256 ^ (b0 :: bs).length :=
            Nat.le_mul_of_pos_left _ (by decide)
          exact Nat.sub_add_cancel hle
        have h2 : (256 ^ (b0 :: bs).length - 1) * 2 ^ 64 + 2 ^ 64 =
            256 ^ (b0 :: bs).length * 2 ^ 64 := by
          rw [Nat.sub_mul, Nat.one_mul]
          have hle : 2 ^ 64 ≤ 256 ^ (b0 :: bs).length * 2 ^ 64 :=
            Nat.le_mul_of_pos_left _ hpow_pos
          exact Nat.sub_add_cancel hle
        have hcomm : 2 ^ 64 * 256 ^ (b0 :: bs).length = 256 ^ (b0 :: bs).length * 2 ^ 64 :=
          Nat.mul_comm _ _
        omega
      have hw_m : w.toBitVec.toNat = m := by
        rw [hw_nat, halg, Nat.mul_add_mod_self_right, Nat.mod_eq_of_lt hm_hi]
      have hw_toInt : w.toInt = signedBE (b0 :: bs) := by
        rw [int64_toInt_of_toNat_ge (hw_m ▸ hm_lo), hw_m]
        unfold signedBE
        simp only [hsignNat, ↓reduceIte, m, List.length_cons, Int.ofNat_eq_natCast]
        omega
      have hfits : fitsI64 (signedBE (b0 :: bs)) = true := by
        rw [← hw_toInt, fitsI64_iff]
        exact int64_toInt_bounds w
      exact ⟨w, rfl, hfits, hw_toInt⟩
    · have hsignNat : ¬(b0.toNat ≥ 128) := fun h => hsign (UInt8.le_iff_toNat_le.mpr h)
      simp only [hsign, ↓reduceIte]
      obtain ⟨w, hw_eq, hw_nat⟩ := int_be_loop_tail (b0 :: bs) (b0 :: bs).length 0 (0 : Int64) (by omega)
      rw [hw_eq]
      simp only [hlen_not_gt, decide_false, Bool.false_and, Bool.false_eq_true, ↓reduceIte]
      have h0_nat : (0 : Int64).toBitVec.toNat = 0 := by decide
      rw [h0_nat, Nat.zero_mul, Nat.zero_add] at hw_nat
      have hbs_pow_le : 256 ^ bs.length ≤ 2 ^ 56 := pow256_le_pow2_56 hbs_len
      have hu_lt : unsignedBE (b0 :: bs) < 2 ^ 63 := by
        simp only [unsignedBE]
        have hrest_lt : unsignedBE bs < 256 ^ bs.length := unsignedBE_lt bs
        have hmul : b0.toNat * 256 ^ bs.length ≤ 127 * 256 ^ bs.length :=
          Nat.mul_le_mul_right _ (by omega)
        omega
      have hw_u : w.toBitVec.toNat = unsignedBE (b0 :: bs) := by
        rw [hw_nat, Nat.mod_eq_of_lt (by omega)]
      have hw_toInt : w.toInt = signedBE (b0 :: bs) := by
        rw [int64_toInt_of_toNat_lt (hw_u ▸ hu_lt), hw_u]
        unfold signedBE
        simp only [hsignNat, ↓reduceIte]
      have hfits : fitsI64 (signedBE (b0 :: bs)) = true := by
        rw [← hw_toInt, fitsI64_iff]
        exact int64_toInt_bounds w
      exact ⟨w, rfl, hfits, hw_toInt⟩

private theorem int_be_long {b : List UInt8} (hlen : b.length > 8) :
    (∀ v : Int64, int_be_ref b = some v → fitsI64 (signedBE b) = true ∧ v.toInt = signedBE b) ∧
    (fitsI64 (signedBE b) = true → ∃ v : Int64, int_be_ref b = some v ∧ v.toInt = signedBE b) := by
  let pre := b.take (b.length - 8)
  let suf := b.drop (b.length - 8)
  have hsplit : pre ++ suf = b := List.take_append_drop (b.length - 8) b
  have hpre_len : pre.length = b.length - 8 := by
    dsimp [pre]; rw [List.length_take]; omega
  have hsuf_len : suf.length = 8 := by
    dsimp [suf]; rw [List.length_drop]; omega
  have hlen_sum : pre.length + 8 = b.length := by omega
  cases hpre : pre with
  | nil =>
    have : pre.length = 0 := by rw [hpre]; rfl
    omega
  | cons b0 preTail =>
    have hb_eq : b = b0 :: (preTail ++ suf) := by
      rw [← hsplit, hpre, List.cons_append]
    have hpow8 : 256 ^ suf.length = 2 ^ 64 := by rw [hsuf_len]
    have hsuf_lt : unsignedBE suf < 2 ^ 64 := by
      rw [← hpow8]; exact unsignedBE_lt suf
    have hu_b : unsignedBE b = unsignedBE (b0 :: preTail) * 2 ^ 64 + unsignedBE suf := by
      rw [← hsplit, hpre, unsignedBE_append, hpow8]
    have hpow_b : 256 ^ b.length = 256 ^ (b0 :: preTail).length * 2 ^ 64 := by
      rw [← hlen_sum, hpre, Nat.pow_add]
    have hpre_pow_pos : 1 ≤ 256 ^ (b0 :: preTail).length := Nat.one_le_pow _ _ (by omega)
    have hpre_lt : unsignedBE (b0 :: preTail) < 256 ^ (b0 :: preTail).length :=
      unsignedBE_lt (b0 :: preTail)
    by_cases hsign : b0 ≥ (128 : UInt8)
    · have hsignNat : b0.toNat ≥ 128 := UInt8.le_iff_toNat_le.mp hsign
      have hloop_pre :
          int_be_loop b b.length 0 (-1 : Int64) =
            if (b0 :: preTail).all (fun byte => byte == (255 : UInt8))
            then int_be_loop suf b.length (b0 :: preTail).length (-1 : Int64)
            else none := by
        have h := int_be_loop_prefix (b0 :: preTail) suf b.length 0 (-1 : Int64)
          (by rw [← hpre]; omega)
        rw [← hpre, hsplit] at h
        have hltm1 : (-1 : Int64) < (0 : Int64) := by decide
        simp only [hltm1, ↓reduceIte, hpre, Nat.zero_add] at h
        exact h
      obtain ⟨w, hw_eq, hw_nat⟩ :=
        int_be_loop_tail suf b.length (b0 :: preTail).length (-1 : Int64) (by rw [← hpre]; omega)
      have hw_suf : w.toBitVec.toNat = unsignedBE suf := by
        rw [hw_nat, hpow8, Nat.mul_add_mod_self_right, Nat.mod_eq_of_lt hsuf_lt]
      have hsigned : signedBE b =
          Int.ofNat (unsignedBE (b0 :: preTail) * 2 ^ 64 + unsignedBE suf) -
          Int.ofNat (256 ^ (b0 :: preTail).length * 2 ^ 64) := by
        conv => lhs; rw [hb_eq]
        unfold signedBE
        simp only [hsignNat, ↓reduceIte]
        have hlen_eq : (preTail ++ suf).length + 1 = b.length := by
          rw [hb_eq]; simp
        rw [hlen_eq, ← hb_eq, hu_b, hpow_b]
      cases hall : (b0 :: preTail).all (fun byte => byte == (255 : UInt8))
      · -- Prefix not all 0xFF: int_be_ref returns none and signedBE overflows below I64_MIN
        have hint : int_be_ref b = none := by
          conv => lhs; rw [hb_eq]
          unfold int_be_ref
          simp only [hsign, ↓reduceIte]
          rw [← hb_eq, hloop_pre, hall]
          simp
        have hpre_ne : unsignedBE (b0 :: preTail) ≠ 256 ^ (b0 :: preTail).length - 1 := by
          intro heq
          have := (unsignedBE_eq_max_iff (b0 :: preTail)).mp heq
          rw [hall] at this
          exact Bool.false_ne_true this
        have hpre_le2 : unsignedBE (b0 :: preTail) + 2 ≤ 256 ^ (b0 :: preTail).length := by omega
        have hmul_le : (unsignedBE (b0 :: preTail) + 2) * 2 ^ 64 ≤
            256 ^ (b0 :: preTail).length * 2 ^ 64 :=
          Nat.mul_le_mul_right _ hpre_le2
        have hnotfits : fitsI64 (signedBE b) = false := by
          rw [Bool.eq_false_iff]
          intro hfits
          have ⟨hlo, _⟩ := (fitsI64_iff _).mp hfits
          rw [hsigned] at hlo
          simp only [I64_MIN, Int.ofNat_eq_natCast] at hlo
          omega
        constructor
        · intro v hv; rw [hint] at hv; cases hv
        · intro hfits; rw [hnotfits] at hfits; cases hfits
      · -- Prefix all 0xFF
        have hpre_max : unsignedBE (b0 :: preTail) = 256 ^ (b0 :: preTail).length - 1 :=
          (unsignedBE_eq_max_iff (b0 :: preTail)).mpr hall
        have hsigned_suf : signedBE b = Int.ofNat (unsignedBE suf) - 2 ^ 64 := by
          rw [hsigned, hpre_max]
          have hsub : (256 ^ (b0 :: preTail).length - 1) * 2 ^ 64 + 2 ^ 64 =
              256 ^ (b0 :: preTail).length * 2 ^ 64 := by
            rw [Nat.sub_mul, Nat.one_mul]
            exact Nat.sub_add_cancel (Nat.le_mul_of_pos_left _ hpre_pow_pos)
          simp only [Int.ofNat_eq_natCast]
          omega
        have hint_loop : int_be_loop b b.length 0 (-1 : Int64) = some w := by
          rw [hloop_pre, hall]; simp only [↓reduceIte]; exact hw_eq
        by_cases hsuf_hi : 2 ^ 63 ≤ unsignedBE suf
        · have hw_neg : w < (0 : Int64) := (int64_lt_zero_iff_toNat w).mpr (hw_suf ▸ hsuf_hi)
          have hint : int_be_ref b = some w := by
            conv => lhs; rw [hb_eq]
            unfold int_be_ref
            simp only [hsign, ↓reduceIte]
            rw [← hb_eq, hint_loop]
            simp [hlen, hw_neg]
          have hw_toInt : w.toInt = signedBE b := by
            rw [int64_toInt_of_toNat_ge (hw_suf ▸ hsuf_hi), hw_suf, hsigned_suf]
          have hfits : fitsI64 (signedBE b) = true := by
            rw [← hw_toInt, fitsI64_iff]
            exact int64_toInt_bounds w
          constructor
          · intro v hv
            rw [hint] at hv
            cases hv
            exact ⟨hfits, hw_toInt⟩
          · intro _
            exact ⟨w, hint, hw_toInt⟩
        · have hw_not_neg : ¬(w < (0 : Int64)) := by
            rw [int64_lt_zero_iff_toNat, hw_suf]; omega
          have hint : int_be_ref b = none := by
            conv => lhs; rw [hb_eq]
            unfold int_be_ref
            simp only [hsign, ↓reduceIte]
            rw [← hb_eq, hint_loop]
            simp [hlen, hw_not_neg]
          have hnotfits : fitsI64 (signedBE b) = false := by
            rw [Bool.eq_false_iff]
            intro hfits
            have ⟨hlo, _⟩ := (fitsI64_iff _).mp hfits
            rw [hsigned_suf] at hlo
            simp only [I64_MIN, Int.ofNat_eq_natCast] at hlo
            omega
          constructor
          · intro v hv; rw [hint] at hv; cases hv
          · intro hfits; rw [hnotfits] at hfits; cases hfits
    · -- Non-negative sign bit (b0 < 128)
      have hsignNat : ¬(b0.toNat ≥ 128) := fun h => hsign (UInt8.le_iff_toNat_le.mpr h)
      have hloop_pre :
          int_be_loop b b.length 0 (0 : Int64) =
            if (b0 :: preTail).all (fun byte => byte == (0 : UInt8))
            then int_be_loop suf b.length (b0 :: preTail).length (0 : Int64)
            else none := by
        have h := int_be_loop_prefix (b0 :: preTail) suf b.length 0 (0 : Int64)
          (by rw [← hpre]; omega)
        rw [← hpre, hsplit] at h
        have hnotlt0 : ¬((0 : Int64) < (0 : Int64)) := by decide
        simp only [hnotlt0, ↓reduceIte, hpre, Nat.zero_add] at h
        exact h
      obtain ⟨w, hw_eq, hw_nat⟩ :=
        int_be_loop_tail suf b.length (b0 :: preTail).length (0 : Int64) (by rw [← hpre]; omega)
      have hw_suf : w.toBitVec.toNat = unsignedBE suf := by
        rw [hw_nat, hpow8, Nat.mul_add_mod_self_right, Nat.mod_eq_of_lt hsuf_lt]
      have hsigned : signedBE b =
          Int.ofNat (unsignedBE (b0 :: preTail) * 2 ^ 64 + unsignedBE suf) := by
        conv => lhs; rw [hb_eq]
        unfold signedBE
        simp only [hsignNat, ↓reduceIte]
        rw [← hb_eq, hu_b]
      cases hall : (b0 :: preTail).all (fun byte => byte == (0 : UInt8))
      · -- Prefix not all 0x00: int_be_ref returns none and signedBE overflows above I64_MAX
        have hint : int_be_ref b = none := by
          conv => lhs; rw [hb_eq]
          unfold int_be_ref
          simp only [hsign, ↓reduceIte]
          rw [← hb_eq, hloop_pre, hall]
          simp
        have hpre_pos : 1 ≤ unsignedBE (b0 :: preTail) := by
          by_cases h0 : unsignedBE (b0 :: preTail) = 0
          · have := (unsignedBE_eq_zero_iff (b0 :: preTail)).mp h0
            rw [hall] at this
            exact absurd this Bool.false_ne_true
          · omega
        have hmul_ge : 2 ^ 64 ≤ unsignedBE (b0 :: preTail) * 2 ^ 64 :=
          Nat.le_mul_of_pos_left _ hpre_pos
        have hnotfits : fitsI64 (signedBE b) = false := by
          rw [Bool.eq_false_iff]
          intro hfits
          have ⟨_, hhi⟩ := (fitsI64_iff _).mp hfits
          rw [hsigned] at hhi
          simp only [I64_MAX, Int.ofNat_eq_natCast] at hhi
          omega
        constructor
        · intro v hv; rw [hint] at hv; cases hv
        · intro hfits; rw [hnotfits] at hfits; cases hfits
      · -- Prefix all 0x00
        have hpre_zero : unsignedBE (b0 :: preTail) = 0 :=
          (unsignedBE_eq_zero_iff (b0 :: preTail)).mpr hall
        have hsigned_suf : signedBE b = Int.ofNat (unsignedBE suf) := by
          rw [hsigned, hpre_zero, Nat.zero_mul, Nat.zero_add]
        have hint_loop : int_be_loop b b.length 0 (0 : Int64) = some w := by
          rw [hloop_pre, hall]; simp only [↓reduceIte]; exact hw_eq
        by_cases hsuf_lo : unsignedBE suf < 2 ^ 63
        · have hw_not_neg : ¬(w < (0 : Int64)) := by
            rw [int64_lt_zero_iff_toNat, hw_suf]; omega
          have hint : int_be_ref b = some w := by
            conv => lhs; rw [hb_eq]
            unfold int_be_ref
            simp only [hsign, ↓reduceIte]
            rw [← hb_eq, hint_loop]
            simp [hlen, hw_not_neg]
          have hw_toInt : w.toInt = signedBE b := by
            rw [int64_toInt_of_toNat_lt (hw_suf ▸ hsuf_lo), hw_suf, hsigned_suf]
          have hfits : fitsI64 (signedBE b) = true := by
            rw [← hw_toInt, fitsI64_iff]
            exact int64_toInt_bounds w
          constructor
          · intro v hv
            rw [hint] at hv
            cases hv
            exact ⟨hfits, hw_toInt⟩
          · intro _
            exact ⟨w, hint, hw_toInt⟩
        · have hw_neg : w < (0 : Int64) := by
            rw [int64_lt_zero_iff_toNat, hw_suf]; omega
          have hint : int_be_ref b = none := by
            conv => lhs; rw [hb_eq]
            unfold int_be_ref
            simp only [hsign, ↓reduceIte]
            rw [← hb_eq, hint_loop]
            simp [hlen, hw_neg]
          have hnotfits : fitsI64 (signedBE b) = false := by
            rw [Bool.eq_false_iff]
            intro hfits
            have ⟨_, hhi⟩ := (fitsI64_iff _).mp hfits
            rw [hsigned_suf] at hhi
            simp only [I64_MAX, Int.ofNat_eq_natCast] at hhi
            omega
          constructor
          · intro v hv; rw [hint] at hv; cases hv
          · intro hfits; rw [hnotfits] at hfits; cases hfits

theorem int_be_exact (b : List UInt8) (hne : b ≠ []) (hbound : b.length + 8 < UInt64.size) :
    (∀ v : Int64, int_be b = some v → fitsI64 (signedBE b) = true ∧ v.toInt = signedBE b) ∧
    (fitsI64 (signedBE b) = true → ∃ v : Int64, int_be b = some v ∧ v.toInt = signedBE b) := by
  rw [int_be_eq_ref b hbound]
  by_cases hlen : b.length ≤ 8
  · obtain ⟨w, hw_eq, hfits, hw_toInt⟩ := int_be_short hne hlen
    constructor
    · intro v hv
      rw [hw_eq] at hv
      cases hv
      exact ⟨hfits, hw_toInt⟩
    · intro _
      exact ⟨w, hw_eq, hw_toInt⟩
  · exact int_be_long (by omega)

theorem realKeyFullSpec_holds : RealKeyFullSpec := by
  refine ⟨real_key_zeros, real_key_eq_nan_iff, real_key_lt_nan_of_not_isNaN,
    real_key_lt_iff, real_key_eq_iff, rfl, int_be_exact⟩

def solution : ProofContract.ExpectedSolution :=
  { hyp := ProofContract.expectedHyp
    sound := fun _ _ => realKeyFullSpec_holds }

end IcebloodVerify.Compiled.RealKey

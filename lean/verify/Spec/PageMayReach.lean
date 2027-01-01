import Generated.PageMayReach
import Blood.Lemmas

/- What `page_may_reach` of `pkg/scan/unit.blood` has to guarantee: a page that it lets a scan skip holds no row that the
   filter wants. The filter wants `lo..=hi`, and nulls where `or_null` is set. Keeping a page for nothing isn't an error. -/
namespace PageMayReach
open Blood

/-- `overlap_ppm` is 0 only if `min..=max` and `lo..=hi` share no value other than `but`. -/
def OverlapCorrect : Prop :=
  ∀ min max lo hi but v, min ≤ v → v ≤ max → lo ≤ v → v ≤ hi → but ≠ .Some v →
    ∃ n, overlap_ppm.run min max lo hi but = pure n ∧ 0 < n

/-- What is known about a page that was skipped. `ends_of` reads the recorded bounds. -/
def SkipCorrect : Prop :=
  ∀ index page leaf plain nulls nans range, run index page leaf plain nulls nans range = pure false →
    (index.null_pages.items[page.toNat]? = some true ∧ range.or_null = false) ∨
    (index.null_pages.items[page.toNat]? = some false ∧ (range.or_null = true → nulls = false) ∧ plain = true ∧
      ∃ min max least greatest, index.mins.items[page.toNat]? = some min ∧ index.maxs.items[page.toNat]? = some max ∧
        ends_of.run min.items max.items leaf nans = pure (.Some (least, greatest)) ∧
        ∀ v, least ≤ v → v ≤ greatest → ¬ (range.lo ≤ v ∧ v ≤ range.hi))

/-- Bytes of a plain-encoded INT64. -/
def Int64Bytes (bytes : List UInt8) (v : Int64) : Prop := bytes.length = 8 ∧ v = Int64.ofInt (littleEndian bytes)

/-- The same down to the bytes of the file, for an INT64 column: if its recorded bounds are bounds, a page
    with a value in the range isn't skipped. -/
def Int64Correct : Prop :=
  ∀ index page leaf plain nulls nans range min max least greatest v,
    leaf.phys_type = .Int64 →
    index.null_pages.items[page.toNat]? = some false →
    index.mins.items[page.toNat]? = some min → index.maxs.items[page.toNat]? = some max →
    Int64Bytes min.items least → Int64Bytes max.items greatest →
    least ≤ v → v ≤ greatest → range.lo ≤ v → v ≤ range.hi →
    run index page leaf plain nulls nans range = pure true

end PageMayReach

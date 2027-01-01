import Mathlib.Tactic
import Mathlib.Data.Multiset.Sort
import Mathlib.Tactic.DeriveFintype

inductive DBSort where
  | integer
  | string
deriving DecidableEq, BEq

def DBSort.domain : DBSort → Type
  | integer => ℤ
  | string  => String

instance {s : DBSort} : Inhabited s.domain where
  default := match s with
    | .integer => .ofNat 0
    | .string  => "⟨default⟩"

def GlobalDomain : Set ((s : DBSort) × s.domain) :=
  { ⟨_, _⟩ | ∃ (s : DBSort) (_ : s.domain), True }

instance DBSort.instDecidableEqDomain : (s : DBSort) → DecidableEq s.domain
  | .integer => inferInstanceAs (DecidableEq Int)
  | .string  => inferInstanceAs (DecidableEq String)

instance DBSort.instRepr : (s : DBSort) → Repr s.domain
  | .integer => inferInstanceAs (Repr Int)
  | .string  => inferInstanceAs (Repr String)

class HasSorts (α : Type) where
  sorts : α → List DBSort

instance : HasSorts (List DBSort) where
  sorts := id

abbrev sorts [HasSorts α] : α → List DBSort := HasSorts.sorts

abbrev DBTuple : List DBSort → Type
  | []         => Unit
  | [s]        => s.domain
  | s :: ss    => s.domain × DBTuple ss

instance DBTuple.instDecidableEq : (ss : List DBSort) → DecidableEq (DBTuple ss)
  | []            => inferInstanceAs (DecidableEq Unit)
  | [s]           => DBSort.instDecidableEqDomain s
  | s :: s' :: ss =>
      @instDecidableEqProd _ _ (DBSort.instDecidableEqDomain s)
        (DBTuple.instDecidableEq (s' :: ss))

instance DBTuple.instRepr : (ss : List DBSort) → Repr (DBTuple ss)
  | []            => inferInstance
  | [_]           => inferInstance
  | s :: s' :: ss =>
      have : Repr s.domain := inferInstance
      have := DBTuple.instRepr (s' :: ss)
      inferInstance

instance DBTuple.instInhabited : (ss : List DBSort) → Inhabited (DBTuple ss)
  | []            => inferInstance
  | [_]           => inferInstance
  | s :: s' :: ss =>
      have : Repr s.domain := inferInstance
      have := DBTuple.instInhabited (s' :: ss)
      inferInstance

instance : OfNat DBSort.integer.domain n where
  ofNat := Int.ofNat n
instance : Neg DBSort.integer.domain where
  neg n := Int.neg n
instance : LT DBSort.integer.domain := inferInstanceAs (LT ℤ)
instance : DecidableLT DBSort.integer.domain := inferInstanceAs (DecidableLT ℤ)

structure Attribute where
  attrName : String
  sort     : DBSort
deriving DecidableEq, BEq

abbrev List.sorts : List Attribute → List DBSort
  | [] => []
  | ⟨_, s⟩ :: attrs => s :: attrs.sorts

instance : HasSorts (List Attribute) where
  sorts attr := attr.sorts

def DBTuple.asSet {sorts} (f : DBTuple sorts) : Finset (Σ (s : DBSort), s.domain) :=
  match sorts with
  | []          =>  ∅
  | [_]         =>  { ⟨_, f⟩ }
  | _ :: _ :: _ =>  insert ⟨_, f.1⟩ f.2.asSet

abbrev Relation (sorts : List DBSort) :=
  Finset (DBTuple sorts)

unsafe instance (sorts : _) : Repr (Relation sorts) where
  reprPrec R := reprPrec R.val
instance : HasSorts (Relation ss) where
  sorts _ := ss

class Schema where
  Rel : Type
  [fintype : Fintype Rel]
  [decEq : DecidableEq Rel]
  attrs : Rel → List Attribute

attribute [reducible, instance] Schema.fintype Schema.decEq

abbrev Schema.sorts [S : Schema] (R : S.Rel) : List DBSort := (S.attrs R).sorts

structure Database [S : Schema] where
  fact : (R : S.Rel) → Relation (S.sorts R)

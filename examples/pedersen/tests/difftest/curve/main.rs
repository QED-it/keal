//! Curve differential test, Rust half: the same lines as `curve.lean`, from dalek. The scalar
//! lines are dalek's arithmetic; each axiom line prints `true` only if dalek satisfies the axiom
//! on the sample scalars and points.
use {
    curve25519_dalek::{
        constants::RISTRETTO_BASEPOINT_POINT, ristretto::RistrettoPoint, scalar::Scalar,
        traits::Identity,
    },
    num_bigint::BigUint,
    solana_zk_sdk::encryption::pedersen::H,
};

/// `n`, as 32 little-endian bytes.
fn le32(n: &BigUint) -> [u8; 32] {
    let mut b = n.to_bytes_le();
    assert!(b.len() <= 32, "{n} does not fit in 32 bytes");
    b.resize(32, 0);
    b.try_into().unwrap()
}

/// `n < ell` as a dalek scalar.
fn scalar(n: &BigUint) -> Scalar {
    Option::from(Scalar::from_canonical_bytes(le32(n))).expect("not below ell")
}

/// A scalar as its natural number below `ell`, as the Lean half prints it.
fn pr(s: Scalar) -> BigUint {
    BigUint::from_bytes_le(&s.to_bytes())
}

fn main() {
    let one = BigUint::from(1u8);
    let ell = (&one << 252u32) + "27742317777372353535851937790883648493".parse::<BigUint>().unwrap();
    // `ell` is dalek's group order: not a canonical scalar, reduced to zero, `(ell - 1) + 1 = 0`.
    let is_order = bool::from(Scalar::from_canonical_bytes(le32(&ell)).is_none())
        && Scalar::from_bytes_mod_order(le32(&ell)) == Scalar::ZERO
        && scalar(&(&ell - 1u8)) + Scalar::ONE == Scalar::ZERO;
    if is_order {
        println!("ell: {ell}");
    } else {
        println!("ell: not dalek's group order");
    }

    // The Lean half's `edges`, in the same order.
    let edges = [BigUint::from(0u8), one.clone(), BigUint::from(2u8), &ell - 1u8, &one << 128u32,
        &one << 252u32];
    for a in &edges {
        for b in &edges {
            let (x, y) = (scalar(a), scalar(b));
            println!("add {a} {b}: {}", pr(x + y));
            println!("sub {a} {b}: {}", pr(x - y));
            println!("mul {a} {b}: {}", pr(x * y));
        }
    }
    for a in &edges {
        println!("inv {a}: {}", pr(scalar(a).invert()));
    }

    // The point axioms, in `Spec/Curve.lean`'s order, on sample points: the identity, `G`, `H`,
    // `G + H` and `2G + 3H`.
    let (g, h, zero) = (RISTRETTO_BASEPOINT_POINT, *H, RistrettoPoint::identity());
    let points = [zero, g, h, g + h, Scalar::from(2u64) * g + Scalar::from(3u64) * h];
    let scalars: Vec<Scalar> = edges.iter().map(scalar).collect();
    let axioms = [
        ("instAddCommGroupPoint", add_comm_group(&points)),
        ("instModulePoint", module(&scalars, &points)),
        ("smulG_injective", smul_g_injective(&scalars, g)),
        ("H_ne_zero", h != zero),
    ];
    for (name, ok) in axioms {
        println!("ZkSdk.Curve.{name}: {ok}");
    }
}

/// The group laws, on every triple of sample points.
fn add_comm_group(points: &[RistrettoPoint]) -> bool {
    let zero = RistrettoPoint::identity();
    points.iter().all(|&p| {
        p + zero == p
            && p + (-p) == zero
            && points.iter().all(|&q| {
                p + q == q + p
                    && p - q == p + (-q)
                    && points.iter().all(|&r| (p + q) + r == p + (q + r))
            })
    })
}

/// The module laws, on every pair of edge scalars and of sample points. `(ell - 1) + 1` wraps
/// to `0`, so `add_smul` also checks `ell * P = 0`.
fn module(scalars: &[Scalar], points: &[RistrettoPoint]) -> bool {
    let zero = RistrettoPoint::identity();
    points.iter().all(|&p| {
        Scalar::ONE * p == p
            && Scalar::ZERO * p == zero
            && scalars.iter().all(|&a| {
                points.iter().all(|&q| a * (p + q) == a * p + a * q)
                    && scalars.iter().all(|&b| {
                        (a + b) * p == a * p + b * p && (a * b) * p == a * (b * p)
                    })
            })
    })
}

/// Distinct edge scalars give distinct multiples of `G`.
fn smul_g_injective(scalars: &[Scalar], g: RistrettoPoint) -> bool {
    scalars.iter().all(|&a| scalars.iter().all(|&b| (a == b) == (a * g == b * g)))
}

//! Local-only investigation engine. No model or server adapter.
pub mod budget;
pub mod experiment;
pub mod journal;
pub mod json;
pub mod memory;
pub mod policy;
pub mod transport;
mod controller;
mod science;
mod slot;
mod worker;
mod workspace;

pub use controller::{execute, prepare, prepare_with, Controls, Mode};

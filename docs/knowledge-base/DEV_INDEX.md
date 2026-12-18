# Private development index permissions

Checked 17 December 2026. The three Crossref records below identify the version
of record as [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/).
The owner's permission covers only local development indexing of the supplied
article prose. Preserve author credit, article title, DOI, licence link and the
modification notice with the excerpts. No figures, tables, separately credited
material or clinical approval are included.

| Attribution and source | Licence record | Local changes |
| --- | --- | --- |
| Singh, Pal, Shubham, Sarma, Verma, Marotta & Kumar (2023). [Polycystic Ovary Syndrome: Etiology, Current Management, and Future Therapeutics](https://doi.org/10.3390/jcm12041454) | [Crossref](https://api.crossref.org/works/10.3390/jcm12041454) | Selected PMC BioC prose, experimental therapies omitted |
| Bailey, Moore, De & Holland (2025). [Ovarian torsion: a modern approach to management](https://doi.org/10.1111/tog.12985) | [Crossref](https://api.crossref.org/works/10.1111/tog.12985) | Selected prose, line breaks rejoined, reference numbers removed |
| Ghafari, Maftoohi, Samarin, Barani, Banimohammad & Samie (2025). [The last update on polycystic ovary syndrome (PCOS), diagnosis criteria, and novel treatment](https://doi.org/10.1016/j.endmts.2025.100228) | [Crossref](https://api.crossref.org/works/10.1016/j.endmts.2025.100228) | Selected prose, citations and dosing sentences omitted |

Each selection was reformatted and split for local search. Metadata checks do
not authenticate every transcription or confer rights in third-party content.
Recheck any changed source or added material before indexing.

The local manifest and generated library contain the explicit permission flag
and credit line. The Typesense gate checks these against the article ID, URL,
title and licence. Synthetic fixtures retain their existing gate. The four
CC BY-NC-ND records remain excluded pending permission assessment. Cleveland
Clinic is excluded. The local library loader also filters these five records.
The original files remain private. No collection was rebuilt or deployed.

## Owner decision A-26 (17 December 2026): four no-derivatives articles

The owner allowed four CC BY-NC-ND articles for private development search, so
that ovarian cysts and fibroids can be answered locally:

| Source id | Article |
| --- | --- |
| `pmc7938940-one-ovary-review` | [PMC7938940](https://pmc.ncbi.nlm.nih.gov/articles/PMC7938940/) |
| `pmc9277653-fibroids-review` | [PMC9277653](https://pmc.ncbi.nlm.nih.gov/articles/PMC9277653/) |
| `statpearls-ovarian-cyst` | [StatPearls NBK560541](https://www.ncbi.nlm.nih.gov/books/NBK560541/) |
| `mension2024-fibroids-review` | [doi:10.1016/j.jeud.2024.100080](https://doi.org/10.1016/j.jeud.2024.100080) |

Conditions: non-commercial private prototype only; exact quotes with credit and
link; never reworded, summarised or translated (including by a language
model). A sentence that would need editing is dropped instead. Each source needs
both its record in `OWNER_ALLOWED_NC_ND` (`app/services/dev_retrieval.py`) and
`search_index_permitted: true` in the local manifest. Whether excerpting is
within the licence was not legally assessed; this is the owner's judgement.
Cleveland Clinic (all rights reserved) remains excluded. No clinical approval.

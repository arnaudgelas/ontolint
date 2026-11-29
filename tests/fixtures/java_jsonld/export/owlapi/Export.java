import java.io.*;
import org.semanticweb.owlapi.apibinding.OWLManager;
import org.semanticweb.owlapi.model.*;
import org.semanticweb.owlapi.formats.RDFJsonLDDocumentFormat;
public class Export {
  public static void main(String[] a) throws Exception {
    OWLOntologyManager m = OWLManager.createOWLOntologyManager();
    OWLOntology o = m.loadOntologyFromOntologyDocument(new File(a[0]));
    try (OutputStream out = new FileOutputStream(a[1])) { m.saveOntology(o, new RDFJsonLDDocumentFormat(), out); }
  }
}
